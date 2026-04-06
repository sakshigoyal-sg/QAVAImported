"""
Oracle Fusion Test Estimation Engine
Calculates effort, team composition, and timeline for Oracle Fusion test engagements.
No LLM calls — pure calculation from taxonomy data + effort benchmarks.
"""
import json
import math
from pathlib import Path
from typing import Optional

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


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _count_l3s(taxonomy: dict, l0_name: str, l1_name: str) -> int:
    """Count total L3 processes for a given L0 + L1 combination."""
    l1_data = taxonomy.get(l0_name, {}).get("l1s", {}).get(l1_name, {})
    return sum(len(v) for v in l1_data.values())


def _identify_chains(selected_l0s: list) -> list:
    """Return applicable data chains from the set of selected L0 processes."""
    l0_set = set(selected_l0s)
    return [c for c in _DATA_CHAINS if all(l0 in l0_set for l0 in c["l0s"])]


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
    taxonomy      = _load_taxonomy()
    cov_mult      = COVERAGE_MULTIPLIERS.get(coverage, 1.0)
    exp_mult      = EXPERIENCE_MULTIPLIERS.get(team_experience, 1.0)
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
    if manual_script_count and manual_script_count > 0:
        script_count_mode = "manual"
        # Scale l1_breakdown proportionally so per-L1 detail stays meaningful
        if core_scripts > 0:
            scale = manual_script_count / core_scripts
            for row in l1_breakdown:
                row["scripts"] = max(1, round(row["scripts"] * scale))
        core_scripts = manual_script_count

    # Integration + conversion scripts (fixed multipliers, coverage-independent)
    integration_scripts = oic_flows    * 5   # ~5 test cases per OIC flow
    conversion_scripts  = fbdi_objects * 3   # ~3 per FBDI/conversion object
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
        review_lead_d= round((total_scripts * 0.30 * REVIEW_MINS_LEAD * exp_mult) / MINS_PER_DAY, 1)  # lead: 30%
        review_d     = round(review_all_d + review_lead_d, 1)
        exec_d       = round((total_scripts * EXEC_SIT_MINS * exp_mult) / MINS_PER_DAY, 1)
        data_d       = chain_days
        buffer_d     = round(exec_d * 0.15, 1)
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
        total_scenarios = math.ceil(total_scripts * E2E_PCT) + int_scenarios

        # Informational breakdown: distribute proportionally across L1s
        e2e_l1_detail = []  # type: list
        for l0_name, l1_names in selected_scope.items():
            for l1_name in l1_names:
                # find this L1's share of core scripts
                l1_scripts = next(
                    (row["scripts"] for row in l1_breakdown if row["l1"] == l1_name and row["l0"] == l0_name), 0
                )
                l1_scenarios = max(1, math.ceil(l1_scripts * E2E_PCT)) if l1_scripts else 1
                e2e_l1_detail.append({"l0": l0_name, "l1": l1_name, "scenarios": l1_scenarios})

        # E2E effort: compose existing scripts into flows + gap scripts for missing links
        gap_scripts   = math.ceil(total_scenarios * E2E_GAP_SCRIPT_PCT)
        compose_d     = round((total_scenarios * E2E_COMPOSE_MINS * exp_mult) / MINS_PER_DAY, 1)
        gap_write_d   = round((gap_scripts * write_mins * exp_mult) / MINS_PER_DAY, 1)
        write_d       = round(compose_d + gap_write_d, 1)   # total write = compose + gap scripts
        exec_d        = round((total_scenarios * EXEC_E2E_MINS * exp_mult) / MINS_PER_DAY, 1)
        data_d        = round(chain_days * 0.5, 1)          # reuses ~50% of SIT data setup
        buffer_d      = round(exec_d * 0.25, 1)             # 25% for cross-module defects
        total_d       = round(write_d + exec_d + data_d + buffer_d, 1)

        e2e_result = {
            "scenarios":              total_scenarios,
            "gap_scripts":            gap_scripts,
            "integration_scenarios":  int_scenarios,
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
        e2e_reused     = math.ceil(e2e_scenarios_count * 0.50)  # 50% of E2E scenarios reused in UAT
        reused_scripts = sit_reused + e2e_reused
        new_scripts    = math.ceil(reused_scripts * UAT_NEW_PCT)
        uat_scripts    = reused_scripts + new_scripts

        sme_mult       = SME_MULTIPLIERS.get(sme_availability, 1.0)
        # Execution: full script count
        exec_d         = round((uat_scripts * EXEC_UAT_MINS * sme_mult * uat_cycles) / MINS_PER_DAY, 1)
        # Prep: adaptation (5 min) + data identification (10 min) per reused script
        adapt_d        = round((reused_scripts * 5  * exp_mult) / MINS_PER_DAY, 1)   # adapt to UAT context
        data_id_d      = round((uat_scripts * UAT_DATA_ID_MINS * exp_mult) / MINS_PER_DAY, 1)  # identify test data per script
        write_d        = round((new_scripts * write_mins * exp_mult) / MINS_PER_DAY, 1)
        facilit_d      = round(exec_d * 0.40, 1)     # your team: facilitation overhead
        signoff_d      = len(selected_l0s) * 2        # 2 days per L0 pillar for sign-off
        buffer_d       = round(exec_d * 0.20, 1)
        your_d         = round(write_d + adapt_d + data_id_d + facilit_d + signoff_d, 1)
        client_d       = round(exec_d + buffer_d, 1)
        total_d        = round(your_d + client_d, 1)
        facilitators   = math.ceil(uat_personas / 2.5)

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
            "exec_days":           exec_d,
            "signoff_days":        signoff_d,
            "buffer_days":         buffer_d,
            "your_effort_days":    your_d,
            "client_effort_days":  client_d,
            "total_days":          total_d,
        }

    # ── Combined Summary ──────────────────────────────────────────────────────
    all_days = sum(r["total_days"] for r in [sit_result, e2e_result, uat_result] if r)

    analysts_needed  = max(1, math.ceil(total_scripts / 120))
    need_data_spec   = len(chains) >= 3
    team = [
        {"role": "Test Manager",     "count": 1,                         "utilization": "50%"},
        {"role": "Senior Test Lead", "count": 1,                         "utilization": "100%"},
        {"role": "Test Analyst",     "count": min(analysts_needed, 6),   "utilization": "100%"},
    ]
    if need_data_spec:
        team.append({"role": "Data Specialist", "count": 1, "utilization": "100%"})

    team_size       = min(sum(t["count"] for t in team), 8)
    working_people  = team_size - 0.5          # manager at 50%
    calendar_weeks  = math.ceil(all_days / (working_people * 5)) if working_people > 0 else 0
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
        },
    }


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
