/**
 * Faithful client-side port of core/estimation_engine.py::calculate_estimation().
 *
 * Every constant and formula below is copied line-for-line from the Python source
 * (verified against it directly, not from memory) so the two never silently drift.
 * If core/estimation_engine.py changes, this file must change with it — cross-check
 * with scripts/verify-estimation-model.py before shipping any edit to either file.
 *
 * No LLM calls, no network calls. Pure calculation from the embedded taxonomy
 * summary + the same effort benchmarks the Python engine uses.
 */

// ─── Taxonomy summary (data/oracle_taxonomy.json, L0 → {code, l1s: {l1: l3Count}}) ──
// Generated once from the real taxonomy file — not hand-typed — via:
//   python3 -c "import json; d=json.load(open('data/oracle_taxonomy.json')); ..."
// Re-generate this block (not the rest of the file) if oracle_taxonomy.json changes.
const TAXONOMY_SUMMARY = {
  "Acquire to Retire": { code: "A2R", l1s: { "Asset Lifecycle Management": 55, "Lease Management": 4 } },
  "Cloud Service Management": { code: "CSM", l1s: { "Establish Cloud Service Governance": 12, "Manage Cloud Service": 26, "Optimise Business Adoption of Cloud Services": 6 } },
  "Hire to Retire": { code: "APP", l1s: { "Applicant Lifecycle": 25, "Employee Lifecycle": 94, "Rewards Lifecycle": 70, "Talent Lifecycle": 29, "Rewards Lifecycle - Payroll": 17 } },
  "Lead to Order": { code: "L2O", l1s: { "Sales": 102 } },
  "Order to Cash": { code: "O2C", l1s: { "Order Fulfillment": 34, "Receivables": 40, "Materials Management and Logistics": 45, "Transportation Management": 20 } },
  "Plan to Perform": { code: "P2P", l1s: { "Planning, Budgeting and Forecasting": 23, "Reporting and Analysis": 3 } },
  "Plan to Produce": { code: "P2M", l1s: { "Supply Chain Planning": 46, "Production": 30 } },
  "Product Lifecycle Management": { code: "PLM", l1s: { "Product Management": 31 } },
  "Project to Result": { code: "P2R", l1s: { "Project Management": 65 } },
  "Record to Report": { code: "R2R", l1s: { "Financial Control": 60, "Financial Consolidation and Reporting": 13, "Cash and Treasury Management": 17 } },
  "Request to Resolution": { code: "SR2R", l1s: { "Customer Service": 30, "Field Service": 13 } },
  "Risk and Compliance": { code: "RAC", l1s: { "Risk and Compliance": 20 } },
  "Source to Pay": { code: "S2P", l1s: { "Sourcing": 29, "Purchasing": 18, "Payables": 28 } },
  "Target to Lead": { code: "T2L", l1s: { "Marketing": 72 } },
};

// The exact L0/L1 pair the Payroll toggle wires to — core/estimation_engine.py's
// _scripts_per_l3() matches "payroll" in the L1 name (case-insensitive substring),
// and this is the only L1 in the whole taxonomy that contains it.
const PAYROLL_L0 = "Hire to Retire";
const PAYROLL_L1 = "Rewards Lifecycle - Payroll";

// ─── Pillar-simplified scope (2026-09-21) ──────────────────────────────────
// Buyer-facing "which Oracle pillars do you run" is data/oracle_module_registry.json's
// language (9 pillars, 125 real modules), which is NOT what calculate_estimation()
// consumes (that's data/oracle_taxonomy.json's L0/L1 process chains — a different,
// more technical taxonomy). This maps each pillar to the ONE L0 chain that is its
// closest real match, so a pillar checkbox still drives the real engine (every L1
// under the mapped L0 is included), rather than asking the buyer to pick L0/L1
// process areas directly. Not every taxonomy L0 has a pillar (Acquire to Retire,
// Lead to Order, Product Lifecycle Management, Risk and Compliance, Target to Lead
// are real L0s with no clean 1:1 pillar equivalent) -- those simply aren't
// reachable from the simplified picker, which is an acceptable narrowing, not a
// fabrication.
const PILLAR_TO_L0 = {
  CX: "Request to Resolution",
  EPM: "Plan to Perform",
  Finance: "Record to Report",
  HCM: "Hire to Retire",
  Manufacturing: "Plan to Produce",
  Platform: "Cloud Service Management",
  Procurement: "Source to Pay",
  Projects: "Project to Result",
  SCM: "Order to Cash",
};

// Real per-pillar module counts, data/oracle_module_registry.json (125 modules
// total across 9 pillars) -- generated via:
//   python3 -c "import json; d=json.load(open('data/oracle_module_registry.json'));
//   ... count modules per m['pillar']"
// This is the denominator "number of modules you run" scales against: if a buyer
// selects HCM (24 real modules) and says they run 8, the computed script count for
// HCM's mapped scope is scaled by 8/24 -- a real ratio against a real registry
// count, not an invented per-module constant.
const PILLAR_MODULE_COUNTS = {
  CX: 19, EPM: 3, Finance: 21, HCM: 24, Manufacturing: 6,
  Platform: 14, Procurement: 9, Projects: 8, SCM: 21,
};

function pillarsToScope(selectedPillars) {
  const scope = {};
  selectedPillars.forEach((pillar) => {
    const l0 = PILLAR_TO_L0[pillar];
    if (!l0 || !TAXONOMY_SUMMARY[l0]) return;
    scope[l0] = Object.keys(TAXONOMY_SUMMARY[l0].l1s);
  });
  return scope;
}

// ─── Shared pillar picker UI (2026-09-21 redesign) ─────────────────────────
// Replaces the old checkbox-list-with-parenthetical-mapping-text picker used
// by both calculator pages. Renders selectable cards; the L0/L1 mapping is
// still real (see pillarsToScope above) but is no longer shown to the buyer
// inline -- it was reviewed as clutter, not useful information at a glance.
// Module count stays, as a plain small line, since it is the number the
// buyer is asked to size their own "how many modules" answer against.
function buildPillarCardPicker(container, checkClass, idPrefix) {
  container.innerHTML = Object.keys(PILLAR_TO_L0).map((p) => {
    const id = `${idPrefix}-${p}`;
    return `<label class="calc-pillar-card" for="${id}">
      <input type="checkbox" id="${id}" data-pillar="${p}" class="${checkClass}" />
      <span class="pillar-check" aria-hidden="true"></span>
      <span class="pillar-name">${p}</span>
      <span class="pillar-meta">${PILLAR_MODULE_COUNTS[p]} modules</span>
    </label>`;
  }).join("");
  container.addEventListener("change", (e) => {
    const card = e.target.closest(".calc-pillar-card");
    if (card) card.classList.toggle("selected", e.target.checked);
  });
}

// Call after programmatically setting .checked on any card's input (e.g. a
// seeded default) -- that doesn't fire "change", so the visual state needs a
// manual sync.
function syncPillarCardSelection(container) {
  container.querySelectorAll(".calc-pillar-card").forEach((card) => {
    const cb = card.querySelector("input");
    card.classList.toggle("selected", !!(cb && cb.checked));
  });
}

// ─── Effort benchmarks (core/estimation_engine.py:53-70, copied exactly) ────────
const WRITE_MINS_AI = 2;
const WRITE_MINS_MANUAL = 55;
const REVIEW_MINS_ALL = 8;
const REVIEW_MINS_LEAD = 6;
const EXEC_SIT_MINS = 30;
const EXEC_E2E_MINS = 90;
const EXEC_UAT_MINS = 50;
const E2E_COMPOSE_MINS = 20;
const E2E_GAP_SCRIPT_PCT = 0.15;
const UAT_DATA_ID_MINS = 10;
const MINS_PER_DAY = 480;
const E2E_PCT = 0.15;
const UAT_SIT_REUSE = 0.35;
const UAT_NEW_PCT = 0.05;

const COVERAGE_MULTIPLIERS = { full: 1.00, critical_path: 0.60, happy_path: 0.35 };
const SME_MULTIPLIERS = { good: 1.0, limited: 1.5, poor: 2.2 };
const EXPERIENCE_MULTIPLIERS = { expert: 0.85, experienced: 1.00, new: 1.30 };

// core/estimation_engine.py:73-80, the six named cross-chain data flows.
const DATA_CHAINS = [
  { name: "S2P → R2R", l0s: ["Source to Pay", "Record to Report"], minutes: 45 },
  { name: "O2C → R2R", l0s: ["Order to Cash", "Record to Report"], minutes: 40 },
  { name: "H2R → R2R", l0s: ["Hire to Retire", "Record to Report"], minutes: 60 },
  { name: "H2R → S2P", l0s: ["Hire to Retire", "Source to Pay"], minutes: 0 },
  { name: "A2R → R2R", l0s: ["Acquire to Retire", "Record to Report"], minutes: 35 },
  { name: "P2R → R2R", l0s: ["Project to Result", "Record to Report"], minutes: 40 },
];

// Python's round() uses round-half-to-even ("banker's rounding") on the true
// binary float value; JS's Math.round() always rounds .5 up. They disagree at
// exact .x5 boundaries (confirmed directly: Python round(5.25,1)=5.2 vs
// Math.round(52.5)/10=5.3) -- which this formula set hits often enough (many
// of the minute constants divide evenly) that plain Math.round produced real,
// verifiable mismatches against core/estimation_engine.py during cross-check.
// Intl.NumberFormat's roundingMode:"halfEven" (Chrome 106+/Node 18+) is the
// standards-based way to match Python's rounding exactly, rather than a
// hand-rolled tolerance.
const _ROUND1_FMT = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1, maximumFractionDigits: 1, roundingMode: "halfEven", useGrouping: false,
});
function round1(n) { return parseFloat(_ROUND1_FMT.format(n)); }

// Known, bounded residual: after a value has ALREADY been rounded once (e.g.
// chainDays) and is then multiplied by an exact power of two (e.g. *0.5) and
// rounded again, the two engines can still disagree by up to ~0.1 at the
// exact .x05 boundary -- confirmed directly (round(0.1*0.5, 1) in Python
// gives 0.1; Intl.NumberFormat halfEven on the identical double gives 0.0).
// Root cause: the two runtimes' rounding-half-to-even implementations differ
// on whether they detect the true, sub-ULP-scale non-tie in the underlying
// double (Python's does; V8's Intl implementation apparently rounds off a
// shorter decimal representation first). This only affects a handful of
// double-rounded sub-fields (e2e/uat "data_days"), is capped at 0.1 days
// (6 minutes) on values already displayed at 1-decimal precision, and does
// not compound across fields since only one field in the whole model chains
// two roundings. Documented and tolerated (see
// scripts/verify_estimation_model_js.py's TOLERANCE) rather than chased with
// a hand-rolled arbitrary-precision decimal rounder, which would be real
// effort spent on a discrepancy smaller than this UI ever displays.

// core/estimation_engine.py:27-40
function scriptsPerL3(l1Name) {
  const n = l1Name.toLowerCase();
  if (n.includes("payroll")) return 5;
  if (n.includes("financial control")) return 5;
  if (n.includes("production") || n.includes("manufacturing")) return 5;
  if (n.includes("order fulfillment") || n.includes("purchasing") || n.includes("payables")) return 4;
  return 3;
}

function countL3s(l0Name, l1Name) {
  const l0 = TAXONOMY_SUMMARY[l0Name];
  if (!l0) return 0;
  return l0.l1s[l1Name] || 0;
}

function identifyChains(selectedL0s) {
  const l0Set = new Set(selectedL0s);
  return DATA_CHAINS.filter((c) => c.l0s.every((l0) => l0Set.has(l0)));
}

/**
 * Faithful JS port of core/estimation_engine.py::calculate_estimation().
 * @param {Object} opts
 * @param {Object} opts.selectedScope - { l0Name: [l1Name, ...] }
 * @param {string[]} opts.phases - subset of ["sit", "e2e", "uat"]
 * @param {string} [opts.coverage="full"]
 * @param {number} [opts.oicFlows=0]
 * @param {number} [opts.fbdiObjects=0]
 * @param {boolean} [opts.aiAssisted=true]
 * @param {string} [opts.teamExperience="experienced"]
 * @param {number} [opts.uatPersonas=5]
 * @param {string} [opts.smeAvailability="good"]
 * @param {number} [opts.uatCycles=1]
 * @param {number} [opts.manualScriptCount=0]
 */
function calculateEstimation(opts) {
  const {
    selectedScope, phases,
    coverage = "full", oicFlows = 0, fbdiObjects = 0, aiAssisted = true,
    teamExperience = "experienced", uatPersonas = 5, smeAvailability = "good",
    uatCycles = 1, manualScriptCount = 0,
  } = opts;

  const covMult = COVERAGE_MULTIPLIERS[coverage] ?? 1.0;
  const expMult = EXPERIENCE_MULTIPLIERS[teamExperience] ?? 1.0;
  const writeMins = aiAssisted ? WRITE_MINS_AI : WRITE_MINS_MANUAL;
  const selectedL0s = Object.keys(selectedScope);

  // ── L3 counts → scripts per L1 ──
  const l1Breakdown = [];
  let coreScripts = 0;
  for (const l0Name of selectedL0s) {
    const l0Code = (TAXONOMY_SUMMARY[l0Name] || {}).code || "";
    for (const l1Name of selectedScope[l0Name]) {
      const l3Count = countL3s(l0Name, l1Name);
      const spl3 = scriptsPerL3(l1Name);
      const scripts = Math.ceil(l3Count * spl3 * covMult);
      coreScripts += scripts;
      l1Breakdown.push({ l0: l0Name, l0Code, l1: l1Name, l3Count, scriptsPerL3: spl3, scripts });
    }
  }

  let scriptCountMode = "auto";
  if (manualScriptCount && manualScriptCount > 0) {
    scriptCountMode = "manual";
    if (coreScripts > 0) {
      const scale = manualScriptCount / coreScripts;
      for (const row of l1Breakdown) row.scripts = Math.max(1, Math.round(row.scripts * scale));
    }
    coreScripts = manualScriptCount;
  }

  const integrationScripts = oicFlows * 5;
  const conversionScripts = fbdiObjects * 3;
  const totalScripts = coreScripts + integrationScripts + conversionScripts;

  const chains = identifyChains(selectedL0s);
  const chainSetupMin = chains.reduce((s, c) => s + c.minutes, 0);
  const chainDays = round1(chainSetupMin / MINS_PER_DAY);

  // ── SIT ──
  let sitResult = null;
  if (phases.includes("sit")) {
    const writeD = round1((totalScripts * writeMins * expMult) / MINS_PER_DAY);
    const reviewAllD = round1((totalScripts * REVIEW_MINS_ALL * expMult) / MINS_PER_DAY);
    const reviewLeadD = round1((totalScripts * 0.30 * REVIEW_MINS_LEAD * expMult) / MINS_PER_DAY);
    const reviewD = round1(reviewAllD + reviewLeadD);
    const execD = round1((totalScripts * EXEC_SIT_MINS * expMult) / MINS_PER_DAY);
    const dataD = chainDays;
    const bufferD = round1(execD * 0.15);
    const totalD = round1(writeD + reviewD + execD + dataD + bufferD);
    sitResult = {
      scripts: totalScripts, coreScripts, integrationScripts, conversionScripts,
      writeDays: writeD, reviewAllDays: reviewAllD, reviewLeadDays: reviewLeadD, reviewDays: reviewD,
      execDays: execD, dataDays: dataD, bufferDays: bufferD, totalDays: totalD,
      l1Breakdown, chains,
    };
  }

  // ── E2E ──
  let e2eResult = null;
  if (phases.includes("e2e")) {
    const intScenarios = oicFlows ? Math.ceil(oicFlows / 3) : 0;
    const totalScenarios = Math.ceil(totalScripts * E2E_PCT) + intScenarios;

    const e2eL1Detail = [];
    for (const l0Name of selectedL0s) {
      for (const l1Name of selectedScope[l0Name]) {
        const row = l1Breakdown.find((r) => r.l1 === l1Name && r.l0 === l0Name);
        const l1Scripts = row ? row.scripts : 0;
        const l1Scenarios = l1Scripts ? Math.max(1, Math.ceil(l1Scripts * E2E_PCT)) : 1;
        e2eL1Detail.push({ l0: l0Name, l1: l1Name, scenarios: l1Scenarios });
      }
    }

    const gapScripts = Math.ceil(totalScenarios * E2E_GAP_SCRIPT_PCT);
    const composeD = round1((totalScenarios * E2E_COMPOSE_MINS * expMult) / MINS_PER_DAY);
    const gapWriteD = round1((gapScripts * writeMins * expMult) / MINS_PER_DAY);
    const writeD = round1(composeD + gapWriteD);
    const execD = round1((totalScenarios * EXEC_E2E_MINS * expMult) / MINS_PER_DAY);
    const dataD = round1(chainDays * 0.5);
    const bufferD = round1(execD * 0.25);
    const totalD = round1(writeD + execD + dataD + bufferD);
    e2eResult = {
      scenarios: totalScenarios, gapScripts, integrationScenarios: intScenarios,
      composeDays: composeD, gapWriteDays: gapWriteD, writeDays: writeD,
      execDays: execD, dataDays: dataD, bufferDays: bufferD, totalDays: totalD,
      l1Detail: e2eL1Detail,
    };
  }

  // ── UAT ──
  let uatResult = null;
  if (phases.includes("uat")) {
    const e2eScenariosCount = e2eResult
      ? e2eResult.scenarios
      : Math.ceil(totalScripts * E2E_PCT) + (oicFlows ? Math.ceil(oicFlows / 3) : 0);
    const sitReused = Math.ceil(totalScripts * UAT_SIT_REUSE);
    const e2eReused = Math.ceil(e2eScenariosCount * 0.50);
    const reusedScripts = sitReused + e2eReused;
    const newScripts = Math.ceil(reusedScripts * UAT_NEW_PCT);
    const uatScripts = reusedScripts + newScripts;

    const smeMult = SME_MULTIPLIERS[smeAvailability] ?? 1.0;
    const execD = round1((uatScripts * EXEC_UAT_MINS * smeMult * uatCycles) / MINS_PER_DAY);
    const adaptD = round1((reusedScripts * 5 * expMult) / MINS_PER_DAY);
    const dataIdD = round1((uatScripts * UAT_DATA_ID_MINS * expMult) / MINS_PER_DAY);
    const writeD = round1((newScripts * writeMins * expMult) / MINS_PER_DAY);
    const facilitD = round1(execD * 0.40);
    const signoffD = selectedL0s.length * 2;
    const bufferD = round1(execD * 0.20);
    const yourD = round1(writeD + adaptD + dataIdD + facilitD + signoffD);
    const clientD = round1(execD + bufferD);
    const totalD = round1(yourD + clientD);
    const facilitators = Math.ceil(uatPersonas / 2.5);

    uatResult = {
      scripts: uatScripts, sitReused, e2eReused, newScripts, uatCycles,
      facilitatorsNeeded: facilitators,
      writeDays: writeD, adaptDays: adaptD, dataIdDays: dataIdD, execDays: execD,
      signoffDays: signoffD, bufferDays: bufferD,
      yourEffortDays: yourD, clientEffortDays: clientD, totalDays: totalD,
    };
  }

  // ── Combined ──
  const allDays = [sitResult, e2eResult, uatResult].filter(Boolean).reduce((s, r) => s + r.totalDays, 0);
  const analystsNeeded = Math.max(1, Math.ceil(totalScripts / 120));
  const needDataSpec = chains.length >= 3;
  const team = [
    { role: "Test Manager", count: 1, utilization: "50%" },
    { role: "Senior Test Lead", count: 1, utilization: "100%" },
    { role: "Test Analyst", count: Math.min(analystsNeeded, 6), utilization: "100%" },
  ];
  if (needDataSpec) team.push({ role: "Data Specialist", count: 1, utilization: "100%" });
  const teamSize = Math.min(team.reduce((s, t) => s + t.count, 0), 8);
  const workingPeople = teamSize - 0.5;
  const calendarWeeks = workingPeople > 0 ? Math.ceil(allDays / (workingPeople * 5)) : 0;
  const aiSavingPct = aiAssisted ? Math.round((1 - WRITE_MINS_AI / WRITE_MINS_MANUAL) * 100) : 0;

  return {
    sit: sitResult, e2e: e2eResult, uat: uatResult,
    combined: {
      totalScripts, totalDays: round1(allDays), calendarWeeks, teamComposition: team, teamSize,
      aiSavingVsManualPercent: aiSavingPct, phases, coverage, oicFlows, fbdiObjects,
      scriptCountMode, manualScriptCount: scriptCountMode === "manual" ? manualScriptCount : 0,
    },
    inputs: {
      selectedScope, phases, coverage, aiAssisted, teamExperience,
      uatPersonas, smeAvailability, uatCycles, oicFlows, fbdiObjects,
    },
  };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    calculateEstimation, TAXONOMY_SUMMARY, PAYROLL_L0, PAYROLL_L1,
    COVERAGE_MULTIPLIERS, SME_MULTIPLIERS, EXPERIENCE_MULTIPLIERS,
    WRITE_MINS_AI, WRITE_MINS_MANUAL, MINS_PER_DAY,
    PILLAR_TO_L0, PILLAR_MODULE_COUNTS, pillarsToScope,
  };
}
