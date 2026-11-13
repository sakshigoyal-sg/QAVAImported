"""
Oracle Fusion Test Estimation Engine
Calculates effort, team composition, and timeline for Oracle Fusion test engagements.
No LLM calls — pure calculation from taxonomy data + effort benchmarks.

Every figure is derived from the module-level benchmark constants below and from
the selected taxonomy scope; ``calculate_estimation`` returns the constants it
actually used under ``assumptions`` so a report never has to restate (and drift
from) them. Inputs are validated: an unknown scope, a misspelt option or a
negative count raises ``EstimationInputError`` instead of silently producing a
number for a different question.
"""
import json
import math
from pathlib import Path
from typing import Dict, List, Optional

# ─── Taxonomy ─────────────────────────────────────────────────────────────────

_TAXONOMY_PATH = Path(__file__).parent.parent / "data" / "oracle_taxonomy.json"
_taxonomy: Optional[dict] = None


def _load_taxonomy() -> dict:
    global _taxonomy
    if _taxonomy is None:
        with open(_TAXONOMY_PATH, "r", encoding="utf-8") as f:
            _taxonomy = json.load(f)
    return _taxonomy


# ─── Complexity: Scripts per L3 ───────────────────────────────────────────────

def _scripts_per_l3(l1_name: str) -> int:
    """Return the scripts-per-L3 multiplier based on L1 complexity category.
    Range: 3–5 scripts per L3 (happy path + 1-2 negatives + edge case).
    """
    n = l1_name.lower()
    if "payroll" in n:
        return 5   # most complex: payroll rules, statutory, multiple scenarios
    if "financial control" in n:
        return 5   # period close, journals, tax — high test density
    if "production" in n or "manufacturing" in n:
        return 5   # work orders, BOM, complex flows
    if "order fulfillment" in n or "purchasing" in n or "payables" in n:
        return 4   # transactional, moderate complexity
    return 3       # standard processes — happy path + 1-2 negatives


# ─── Coverage Multipliers ─────────────────────────────────────────────────────

COVERAGE_MULTIPLIERS = {
    "full":          1.00,
    "critical_path": 0.60,
    "happy_path":    0.35,
}

# ─── Effort Benchmarks ────────────────────────────────────────────────────────

WRITE_MINS_AI     = 2    # AI generates script — near-instant, analyst just triggers
WRITE_MINS_MANUAL = 55   # Manual scripting
REVIEW_MINS_ALL   = 8    # Analyst review of every script (range 6–10 min, avg 8)
REVIEW_MINS_LEAD  = 6    # Additional lead review on complex scripts (30% of scripts)
EXEC_SIT_MINS     = 30   # Execute 1 script in SIT
EXEC_E2E_MINS     = 90   # Execute 1 scenario in E2E
EXEC_UAT_MINS     = 50   # Execute 1 script in UAT (business users slower)
E2E_COMPOSE_MINS  = 20   # Compose 1 E2E flow from existing SIT scripts (link/orchestrate)
E2E_GAP_SCRIPT_PCT= 0.15 # % of E2E scenarios needing 1 new bridging script
UAT_DATA_ID_MINS  = 10   # Data identification per script (what data, where to find it)
MINS_PER_DAY      = 480  # 1 person-day = 8 hours

# ─── E2E / UAT Ratios ─────────────────────────────────────────────────────────
# E2E scenarios  = 15% of SIT scripts (cross-module flows)
# UAT composition: reuse SIT happy-path (35%) + all E2E + 5% new creation
E2E_PCT         = 0.15
UAT_SIT_REUSE   = 0.35   # fraction of SIT scripts reused in UAT (happy path)
UAT_NEW_PCT     = 0.05   # minimal new scripts created specifically for UAT

# ─── Data Chain Definitions ───────────────────────────────────────────────────

_DATA_CHAINS = [
    {"name": "S2P → R2R", "l0s": ["Source to Pay",    "Record to Report"], "minutes": 45, "reuse": False},
    {"name": "O2C → R2R", "l0s": ["Order to Cash",    "Record to Report"], "minutes": 40, "reuse": False},
    {"name": "H2R → R2R", "l0s": ["Hire to Retire",   "Record to Report"], "minutes": 60, "reuse": False},
    {"name": "H2R → S2P", "l0s": ["Hire to Retire",   "Source to Pay"],    "minutes":  0, "reuse": True},
    {"name": "A2R → R2R", "l0s": ["Acquire to Retire","Record to Report"], "minutes": 35, "reuse": False},
    {"name": "P2R → R2R", "l0s": ["Project to Result","Record to Report"], "minutes": 40, "reuse": False},
]

# ─── SME Availability ─────────────────────────────────────────────────────────

SME_MULTIPLIERS = {
    "good":    1.0,
    "limited": 1.5,
    "poor":    2.2,
}

# ─── Team Experience ──────────────────────────────────────────────────────────

EXPERIENCE_MULTIPLIERS = {
    "expert":      0.85,
    "experienced": 1.00,
    "new":         1.30,
}


# ─── Remaining benchmark percentages (previously inline literals) ─────────────

REVIEW_LEAD_PCT   = 0.30   # share of scripts that also get a lead review
SIT_BUFFER_PCT    = 0.15   # defect fix + retest allowance on SIT execution effort
E2E_DATA_REUSE    = 0.50   # share of SIT data-setup effort E2E reuses
E2E_BUFFER_PCT    = 0.25   # cross-module defects are harder to isolate
UAT_E2E_REUSE     = 0.50   # share of E2E scenarios reused in UAT
UAT_ADAPT_MINS    = 5      # adapt a reused script to the UAT context
UAT_FACILITATION  = 0.40   # facilitation overhead on UAT execution (your team)
UAT_BUFFER_PCT    = 0.20   # UAT defects + client retest allowance
SIGNOFF_DAYS_PER_PILLAR = 2
SCRIPTS_PER_OIC_FLOW = 5
SCRIPTS_PER_FBDI_OBJECT = 3
SCRIPTS_PER_ANALYST = 120  # one analyst per this many scripts when sizing the team
MAX_ANALYSTS = 6
MAX_TEAM_SIZE = 8
PERSONAS_PER_FACILITATOR = 2.5

VALID_PHASES = ("sit", "e2e", "uat")

# Sanity ceilings: not business limits, just "this is a typo" limits.
_MAX_FLOWS = 1000
_MAX_PERSONAS = 500
_MAX_CYCLES = 10
_MAX_MANUAL_SCRIPTS = 100000


class EstimationInputError(ValueError):
    """The estimation request is invalid. The message is safe to show the user."""


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _count_l3s(taxonomy: dict, l0_name: str, l1_name: str) -> int:
    """Count total L3 processes for a given L0 + L1 combination."""
    l1_data = taxonomy.get(l0_name, {}).get("l1s", {}).get(l1_name, {})
    return sum(len(v) for v in l1_data.values())


def _identify_chains(selected_l0s: list) -> list:
    """Return applicable data chains from the set of selected L0 processes."""
    l0_set = set(selected_l0s)
    return [c for c in _DATA_CHAINS if all(l0 in l0_set for l0 in c["l0s"])]


def _allocate(total: int, weights: List[float]) -> List[int]:
    """Split the integer ``total`` across ``weights`` so the parts sum to exactly
    ``total`` (largest-remainder method). With no usable weight the total is
    spread evenly. Used so a per-L1 breakdown always adds up to its headline."""
    n = len(weights)
    if n == 0:
        return []
    total = max(0, int(total))
    weight_sum = float(sum(weights))
    if weight_sum <= 0:
        base, extra = divmod(total, n)
        return [base + (1 if i < extra else 0) for i in range(n)]
    raw = [total * w / weight_sum for w in weights]
    parts = [int(math.floor(x)) for x in raw]
    order = sorted(range(n), key=lambda i: (-(raw[i] - parts[i]), i))
    for i in order[: total - sum(parts)]:
        parts[i] += 1
    return parts


def _as_int(name: str, value, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise EstimationInputError(f"{name} must be a whole number.")
    if int(value) != value:
        raise EstimationInputError(f"{name} must be a whole number.")
    value = int(value)
    if value < minimum or value > maximum:
        raise EstimationInputError(f"{name} must be between {minimum} and {maximum}.")
    return value


def validate_estimation_inputs(selected_scope, phases, coverage, oic_flows, fbdi_objects, team_experience,
                               uat_personas, sme_availability, uat_cycles, manual_script_count,
                               taxonomy: Optional[dict] = None) -> dict:
    """Validate and normalise a request. Returns the cleaned values; raises
    ``EstimationInputError`` with a user-facing message on the first problem."""
    taxonomy = taxonomy if taxonomy is not None else _load_taxonomy()

    if not isinstance(selected_scope, dict) or not selected_scope:
        raise EstimationInputError("Select at least one L1 process to estimate.")
    scope: Dict[str, List[str]] = {}
    for l0_name, l1_names in selected_scope.items():
        if l0_name not in taxonomy:
            raise EstimationInputError(f"'{l0_name}' is not a known L0 process.")
        if isinstance(l1_names, str) or not isinstance(l1_names, (list, tuple)):
            raise EstimationInputError(f"The L1 processes for '{l0_name}' must be a list.")
        cleaned: List[str] = []
        for l1_name in l1_names:
            if l1_name not in taxonomy[l0_name].get("l1s", {}):
                raise EstimationInputError(f"'{l1_name}' is not a known L1 process under '{l0_name}'.")
            if l1_name not in cleaned:
                cleaned.append(l1_name)
        if cleaned:
            scope[l0_name] = cleaned
    if not scope:
        raise EstimationInputError("Select at least one L1 process to estimate.")

    if not isinstance(phases, (list, tuple)) or not phases:
        raise EstimationInputError("Choose at least one phase: sit, e2e or uat.")
    bad = [p for p in phases if p not in VALID_PHASES]
    if bad:
        raise EstimationInputError(f"Unknown phase(s): {bad}. Must be sit, e2e or uat.")
    phase_list = [p for p in VALID_PHASES if p in phases]  # canonical order, de-duplicated

    if coverage not in COVERAGE_MULTIPLIERS:
        raise EstimationInputError(f"coverage must be one of: {', '.join(COVERAGE_MULTIPLIERS)}.")
    if team_experience not in EXPERIENCE_MULTIPLIERS:
        raise EstimationInputError(f"team_experience must be one of: {', '.join(EXPERIENCE_MULTIPLIERS)}.")
    if sme_availability not in SME_MULTIPLIERS:
        raise EstimationInputError(f"sme_availability must be one of: {', '.join(SME_MULTIPLIERS)}.")

    return {
        "selected_scope": scope,
        "phases": phase_list,
        "oic_flows": _as_int("oic_flows", oic_flows, 0, _MAX_FLOWS),
        "fbdi_objects": _as_int("fbdi_objects", fbdi_objects, 0, _MAX_FLOWS),
        "uat_personas": _as_int("uat_personas", uat_personas, 1, _MAX_PERSONAS),
        "uat_cycles": _as_int("uat_cycles", uat_cycles, 1, _MAX_CYCLES),
        "manual_script_count": _as_int("manual_script_count", manual_script_count or 0, 0, _MAX_MANUAL_SCRIPTS),
    }


def assumptions_used(ai_assisted: bool, coverage: str, team_experience: str, sme_availability: str) -> dict:
    """The benchmark constants and multipliers a calculation uses, in one place
    for reports. Every minute/percentage a workbook states comes from here."""
    return {
        "write_mins_per_script": WRITE_MINS_AI if ai_assisted else WRITE_MINS_MANUAL,
        "write_mode": "AI-assisted" if ai_assisted else "Manual",
        "write_mins_ai": WRITE_MINS_AI,
        "write_mins_manual": WRITE_MINS_MANUAL,
        "review_mins_all": REVIEW_MINS_ALL,
        "review_mins_lead": REVIEW_MINS_LEAD,
        "review_lead_pct": REVIEW_LEAD_PCT,
        "exec_sit_mins": EXEC_SIT_MINS,
        "exec_e2e_mins": EXEC_E2E_MINS,
        "exec_uat_mins": EXEC_UAT_MINS,
        "e2e_compose_mins": E2E_COMPOSE_MINS,
        "e2e_gap_script_pct": E2E_GAP_SCRIPT_PCT,
        "e2e_pct": E2E_PCT,
        "uat_sit_reuse": UAT_SIT_REUSE,
        "uat_e2e_reuse": UAT_E2E_REUSE,
        "uat_new_pct": UAT_NEW_PCT,
        "uat_adapt_mins": UAT_ADAPT_MINS,
        "uat_data_id_mins": UAT_DATA_ID_MINS,
        "sit_buffer_pct": SIT_BUFFER_PCT,
        "e2e_buffer_pct": E2E_BUFFER_PCT,
        "uat_buffer_pct": UAT_BUFFER_PCT,
        "signoff_days_per_pillar": SIGNOFF_DAYS_PER_PILLAR,
        "mins_per_day": MINS_PER_DAY,
        "coverage_multiplier": COVERAGE_MULTIPLIERS[coverage],
        "experience_multiplier": EXPERIENCE_MULTIPLIERS[team_experience],
        "sme_multiplier": SME_MULTIPLIERS[sme_availability],
    }


# ─── Main Estimation Function ─────────────────────────────────────────────────

def calculate_estimation(
    selected_scope: dict,        # {l0_name: [l1_name, ...]}
    phases: list,                # ["sit"] | ["e2e"] | ["uat"] | ["sit","e2e","uat"]
    coverage: str = "full",      # "full" | "critical_path" | "happy_path"
    oic_flows: int = 0,
    fbdi_objects: int = 0,
    ai_assisted: bool = True,
    team_experience: str = "experienced",
    uat_personas: int = 5,
    sme_availability: str = "good",
    uat_cycles: int = 1,
    manual_script_count: int = 0,  # if > 0, overrides auto L3-derived SIT count
) -> dict:
    taxonomy = _load_taxonomy()
    clean = validate_estimation_inputs(
        selected_scope, phases, coverage, oic_flows, fbdi_objects, team_experience,
        uat_personas, sme_availability, uat_cycles, manual_script_count, taxonomy=taxonomy,
    )
    selected_scope      = clean["selected_scope"]
    phases              = clean["phases"]
    oic_flows           = clean["oic_flows"]
    fbdi_objects        = clean["fbdi_objects"]
    uat_personas        = clean["uat_personas"]
    uat_cycles          = clean["uat_cycles"]
    manual_script_count = clean["manual_script_count"]
    ai_assisted         = bool(ai_assisted)

    cov_mult      = COVERAGE_MULTIPLIERS[coverage]
    exp_mult      = EXPERIENCE_MULTIPLIERS[team_experience]
    write_mins    = WRITE_MINS_AI if ai_assisted else WRITE_MINS_MANUAL
    selected_l0s  = list(selected_scope.keys())

    # ── L3 counts → scripts per L1 ────────────────────────────────────────────
    l1_breakdown = []  # type: list
    core_scripts = 0

    for l0_name, l1_names in selected_scope.items():
        l0_code = taxonomy.get(l0_name, {}).get("code", "")
        for l1_name in l1_names:
            l3_count = _count_l3s(taxonomy, l0_name, l1_name)
            spl3     = _scripts_per_l3(l1_name)
            scripts  = math.ceil(l3_count * spl3 * cov_mult)
            core_scripts += scripts
            l1_breakdown.append({
                "l0":              l0_name,
                "l0_code":         l0_code,
                "l1":              l1_name,
                "l3_count":        l3_count,
                "scripts_per_l3":  spl3,
                "scripts":         scripts,
            })

    # Manual override: user supplies expected SIT script count directly
    script_count_mode = "auto"
    if manual_script_count > 0:
        script_count_mode = "manual"
        # Re-allocate the manual total across L1s in proportion to their derived
        # share, so the per-L1 detail still adds up to the headline count.
        shares = _allocate(manual_script_count, [row["scripts"] for row in l1_breakdown])
        for row, scripts in zip(l1_breakdown, shares):
            row["scripts"] = scripts
        core_scripts = manual_script_count

    # Integration + conversion scripts (fixed multipliers, coverage-independent)
    integration_scripts = oic_flows    * SCRIPTS_PER_OIC_FLOW      # ~5 test cases per OIC flow
    conversion_scripts  = fbdi_objects * SCRIPTS_PER_FBDI_OBJECT   # ~3 per FBDI/conversion object
    total_scripts       = core_scripts + integration_scripts + conversion_scripts

    # ── Data chains ───────────────────────────────────────────────────────────
    chains          = _identify_chains(selected_l0s)
    chain_setup_min = sum(c["minutes"] for c in chains)
    chain_days      = round(chain_setup_min / MINS_PER_DAY, 1)

    # ── SIT Phase ─────────────────────────────────────────────────────────────
    sit_result = None  # type: Optional[dict]
    if "sit" in phases:
        write_d      = round((total_scripts * write_mins * exp_mult) / MINS_PER_DAY, 1)
        review_all_d = round((total_scripts * REVIEW_MINS_ALL  * exp_mult) / MINS_PER_DAY, 1)  # all scripts reviewed
        review_lead_d= round((total_scripts * REVIEW_LEAD_PCT * REVIEW_MINS_LEAD * exp_mult) / MINS_PER_DAY, 1)  # lead review
        review_d     = round(review_all_d + review_lead_d, 1)
        exec_d       = round((total_scripts * EXEC_SIT_MINS * exp_mult) / MINS_PER_DAY, 1)
        data_d       = chain_days
        buffer_d     = round(exec_d * SIT_BUFFER_PCT, 1)
        total_d      = round(write_d + review_d + exec_d + data_d + buffer_d, 1)

        sit_result = {
            "scripts":               total_scripts,
            "core_scripts":          core_scripts,
            "integration_scripts":   integration_scripts,
            "conversion_scripts":    conversion_scripts,
            "write_days":            write_d,
            "review_all_days":       review_all_d,
            "review_lead_days":      review_lead_d,
            "review_days":           review_d,
            "exec_days":             exec_d,
            "data_days":             data_d,
            "buffer_days":           buffer_d,
            "total_days":            total_d,
            "l1_breakdown":          l1_breakdown,
            "chains":                chains,
        }

    # ── E2E Phase ─────────────────────────────────────────────────────────────
    e2e_result = None  # type: Optional[dict]
    if "e2e" in phases:
        # E2E scenarios derived proportionally from SIT scripts (not flat per-L1)
        int_scenarios   = math.ceil(oic_flows / 3) if oic_flows else 0
        core_scenarios  = math.ceil(total_scripts * E2E_PCT)
        total_scenarios = core_scenarios + int_scenarios

        # Per-L1 breakdown: the core scenarios allocated in proportion to each
        # L1's share of the SIT scripts, so the rows add up to the core total
        # (integration scenarios are listed on their own line, not smeared over L1s).
        shares = _allocate(core_scenarios, [row["scripts"] for row in l1_breakdown])
        e2e_l1_detail = [
            {"l0": row["l0"], "l1": row["l1"], "scenarios": n} for row, n in zip(l1_breakdown, shares)
        ]  # type: list

        # E2E effort: compose existing scripts into flows + gap scripts for missing links
        gap_scripts   = math.ceil(total_scenarios * E2E_GAP_SCRIPT_PCT)
        compose_d     = round((total_scenarios * E2E_COMPOSE_MINS * exp_mult) / MINS_PER_DAY, 1)
        gap_write_d   = round((gap_scripts * write_mins * exp_mult) / MINS_PER_DAY, 1)
        write_d       = round(compose_d + gap_write_d, 1)   # total write = compose + gap scripts
        exec_d        = round((total_scenarios * EXEC_E2E_MINS * exp_mult) / MINS_PER_DAY, 1)
        data_d        = round(chain_days * E2E_DATA_REUSE, 1)   # reuses part of the SIT data setup
        buffer_d      = round(exec_d * E2E_BUFFER_PCT, 1)       # cross-module defects
        total_d       = round(write_d + exec_d + data_d + buffer_d, 1)

        e2e_result = {
            "scenarios":              total_scenarios,
            "gap_scripts":            gap_scripts,
            "integration_scenarios":  int_scenarios,
            "core_scenarios":         core_scenarios,
            "compose_days":           compose_d,
            "gap_write_days":         gap_write_d,
            "write_days":             write_d,
            "exec_days":              exec_d,
            "data_days":              data_d,
            "buffer_days":            buffer_d,
            "total_days":             total_d,
            "l1_detail":              e2e_l1_detail,
        }

    # ── UAT Phase ─────────────────────────────────────────────────────────────
    uat_result = None  # type: Optional[dict]
    if "uat" in phases:
        # UAT = reused SIT (happy path) + reused E2E + minimal new creation
        e2e_scenarios_count = e2e_result["scenarios"] if e2e_result else (
            math.ceil(total_scripts * E2E_PCT) + (math.ceil(oic_flows / 3) if oic_flows else 0)
        )
        sit_reused     = math.ceil(total_scripts * UAT_SIT_REUSE)
        e2e_reused     = math.ceil(e2e_scenarios_count * UAT_E2E_REUSE)  # share of E2E scenarios reused in UAT
        reused_scripts = sit_reused + e2e_reused
        new_scripts    = math.ceil(reused_scripts * UAT_NEW_PCT)
        uat_scripts    = reused_scripts + new_scripts

        sme_mult       = SME_MULTIPLIERS[sme_availability]
        # Execution: full script count
        exec_d         = round((uat_scripts * EXEC_UAT_MINS * sme_mult * uat_cycles) / MINS_PER_DAY, 1)
        # Prep: adaptation + data identification per reused script
        adapt_d        = round((reused_scripts * UAT_ADAPT_MINS * exp_mult) / MINS_PER_DAY, 1)   # adapt to UAT context
        data_id_d      = round((uat_scripts * UAT_DATA_ID_MINS * exp_mult) / MINS_PER_DAY, 1)  # identify test data per script
        write_d        = round((new_scripts * write_mins * exp_mult) / MINS_PER_DAY, 1)
        facilit_d      = round(exec_d * UAT_FACILITATION, 1)     # your team: facilitation overhead
        signoff_d      = len(selected_l0s) * SIGNOFF_DAYS_PER_PILLAR   # sign-off per L0 pillar
        buffer_d       = round(exec_d * UAT_BUFFER_PCT, 1)
        your_d         = round(write_d + adapt_d + data_id_d + facilit_d + signoff_d, 1)
        client_d       = round(exec_d + buffer_d, 1)
        total_d        = round(your_d + client_d, 1)
        facilitators   = math.ceil(uat_personas / PERSONAS_PER_FACILITATOR)

        uat_result = {
            "scripts":             uat_scripts,
            "sit_reused":          sit_reused,
            "e2e_reused":          e2e_reused,
            "new_scripts":         new_scripts,
            "uat_cycles":          uat_cycles,
            "facilitators_needed": facilitators,
            "write_days":          write_d,
            "adapt_days":          adapt_d,
            "data_id_days":        data_id_d,
            "facilitation_days":   facilit_d,
            "exec_days":           exec_d,
            "signoff_days":        signoff_d,
            "buffer_days":         buffer_d,
            "your_effort_days":    your_d,
            "client_effort_days":  client_d,
            "total_days":          total_d,
        }

    # ── Combined Summary ──────────────────────────────────────────────────────
    all_days = sum(r["total_days"] for r in [sit_result, e2e_result, uat_result] if r)

    analysts_needed  = max(1, math.ceil(total_scripts / SCRIPTS_PER_ANALYST))
    need_data_spec   = len(chains) >= 3
    fixed_roles      = 2 + (1 if need_data_spec else 0)   # manager + lead (+ data specialist)
    # The team is capped at MAX_TEAM_SIZE people in total, so the composition
    # shown always adds up to the team size the calendar is computed from.
    analysts         = max(1, min(analysts_needed, MAX_ANALYSTS, MAX_TEAM_SIZE - fixed_roles))
    team = [
        {"role": "Test Manager",     "count": 1,         "utilization": "50%"},
        {"role": "Senior Test Lead", "count": 1,         "utilization": "100%"},
        {"role": "Test Analyst",     "count": analysts,  "utilization": "100%"},
    ]
    if need_data_spec:
        team.append({"role": "Data Specialist", "count": 1, "utilization": "100%"})

    team_size       = sum(t["count"] for t in team)
    working_people  = team_size - 0.5          # manager at 50%
    calendar_weeks  = math.ceil(all_days / (working_people * 5)) if working_people > 0 else 0
    # Saving on script-WRITING time only (AI minutes vs manual minutes per script).
    ai_saving_pct   = round((1 - WRITE_MINS_AI / WRITE_MINS_MANUAL) * 100) if ai_assisted else 0

    return {
        "sit":      sit_result,
        "e2e":      e2e_result,
        "uat":      uat_result,
        "combined": {
            "total_scripts":                 total_scripts,
            "total_days":                    round(all_days, 1),
            "calendar_weeks":                calendar_weeks,
            "team_composition":              team,
            "team_size":                     team_size,
            "ai_saving_vs_manual_percent":   ai_saving_pct,
            "phases":                        phases,
            "coverage":                      coverage,
            "oic_flows":                     oic_flows,
            "fbdi_objects":                  fbdi_objects,
            "script_count_mode":             script_count_mode,
            "manual_script_count":           manual_script_count if script_count_mode == "manual" else 0,
        },
        "inputs": {
            "selected_scope":    selected_scope,
            "phases":            phases,
            "coverage":          coverage,
            "ai_assisted":       ai_assisted,
            "team_experience":   team_experience,
            "uat_personas":      uat_personas,
            "sme_availability":  sme_availability,
            "uat_cycles":        uat_cycles,
            "oic_flows":         oic_flows,
            "fbdi_objects":      fbdi_objects,
            "manual_script_count": manual_script_count,
        },
        "assumptions": assumptions_used(ai_assisted, coverage, team_experience, sme_availability),
    }


def recalculate_from_result(result: dict) -> dict:
    """Re-derive a full result from the inputs recorded in an earlier one.

    The workbook export uses this instead of trusting the figures a client posts
    back, so every number in the file is one the engine computed. Raises
    ``EstimationInputError`` when the posted result does not record its inputs."""
    inputs = (result or {}).get("inputs") if isinstance(result, dict) else None
    if not isinstance(inputs, dict) or not inputs.get("selected_scope"):
        raise EstimationInputError("This estimation result does not record its inputs. Run the calculation again.")
    manual = inputs.get("manual_script_count")
    if manual is None:
        manual = ((result.get("combined") or {}).get("manual_script_count")) or 0
    return calculate_estimation(
        inputs["selected_scope"], inputs.get("phases") or [], inputs.get("coverage", "full"),
        inputs.get("oic_flows", 0), inputs.get("fbdi_objects", 0), inputs.get("ai_assisted", True),
        inputs.get("team_experience", "experienced"), inputs.get("uat_personas", 5),
        inputs.get("sme_availability", "good"), inputs.get("uat_cycles", 1), manual,
    )


# ─── Taxonomy Summary for Frontend ───────────────────────────────────────────

def get_taxonomy_summary() -> dict:
    """Return a slimmed-down taxonomy dict suitable for the frontend module selector."""
    taxonomy = _load_taxonomy()
    result   = {}
    for l0_name, l0_data in taxonomy.items():
        l1_list = []
        for l1_name, l2_dict in l0_data.get("l1s", {}).items():
            l3_count = sum(len(v) for v in l2_dict.values())
            l1_list.append({
                "name":      l1_name,
                "l2_count":  len(l2_dict),
                "l3_count":  l3_count,
            })
        result[l0_name] = {
            "code":     l0_data.get("code", ""),
            "standard": l0_data.get("standard", True),
            "l1s":      l1_list,
            "l3_count": sum(x["l3_count"] for x in l1_list),
        }
    return result
