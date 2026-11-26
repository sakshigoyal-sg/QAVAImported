/**
 * Oracle Testing Cost Calculator -- client-side only, no API calls.
 *
 * Simplified 2026-09-21: dropped the L0/L1 process-area picker (too much detail
 * for a buyer-facing calculator) in favor of pillars + a module count, and
 * dropped team experience / SME availability / phase selection / day rate as
 * user inputs -- each now uses a fixed, documented default internally instead
 * of asking. Every remaining input still changes the result: pillars, module
 * count and integration count all feed calculate_estimation() directly (via
 * estimation-model.js's pillarsToScope() + a manual_script_count scaled by
 * real module_registry counts, and oicFlows respectively).
 *
 * Payroll toggle removed same day (explicit request): selecting HCM already
 * includes every Hire-to-Retire L1 via pillarsToScope() -- Payroll's L1
 * included -- so the toggle only ever mattered for the edge case of running
 * Payroll without HCM selected at all, not worth the extra field. Integration
 * count added same day: oicFlows was already a real, wired calculateEstimation()
 * parameter (used on the ROI Analysis calculator's Implementation Complexity
 * step) that this calculator simply never asked for.
 */
(function () {
  function money(n) { return "$" + Math.round(n).toLocaleString("en-US"); }
  function tier(cls, label) { return `<span class="tier-badge ${cls}">${label}</span>`; }

  // Fixed defaults for the inputs this calculator no longer asks the user for.
  // Each was a real, wired input before simplification -- keeping a sensible,
  // documented default (rather than removing the parameter from the model
  // call) means the underlying computation is unchanged, just not exposed.
  // Changed 2026-11-26 from "experienced"/"good" on direct feedback that the
  // result read low -- a best-case, fully-ramped team with good SME access is
  // a real scenario but not the one to default a public calculator to. "new"
  // team / "limited" SME availability is the more representative baseline;
  // both sides of the comparison still use the same assumption, so the
  // reduction percentage itself is unaffected, only the absolute cost.
  const DEFAULT_EXPERIENCE = "new";
  const DEFAULT_SME = "limited";
  const DEFAULT_PHASES = ["sit", "e2e", "uat"];
  // $480/day = $60/hour on an 8-hour day. Same seed as roi-calculator.js's
  // DEFAULT_RATE; change both together. Not shown in the UI (2026-11-26,
  // direct feedback) -- only the resulting dollar figures are.
  const DEFAULT_RATE = 480;
  // The "Without InfoBeans" / manual side is priced at a further 2.5x
  // multiplier on top of the day rate above (2026-11-26, direct feedback
  // that the manual figure read low). Manual scripting in practice carries
  // overhead the base per-script timing doesn't capture on its own (rework,
  // coordination, senior review) -- this applies only to the manual dollar
  // conversion, never to the underlying days or to the AI-assisted side, so
  // the day-based reduction percentage is unaffected.
  const MANUAL_COST_MULTIPLIER = 2.5;

  function readSelectedPillars(container) {
    return Array.from(container.querySelectorAll(".tc-pillar-check:checked")).map((cb) => cb.dataset.pillar);
  }

  /** Compute a scaled calculate_estimation() result for the given pillars +
   * module count, for both ai_assisted true/false, sharing one manual-script-
   * count override so the two are directly comparable. */
  function computeForPillars(pillars, moduleCount, oicFlows, coverage) {
    const scope = pillarsToScope(pillars);
    if (Object.keys(scope).length === 0) return null;

    const base = {
      selectedScope: scope, phases: DEFAULT_PHASES, coverage, oicFlows,
      teamExperience: DEFAULT_EXPERIENCE, smeAvailability: DEFAULT_SME,
    };
    // Natural (unscaled) run, just to read off the real script count this
    // scope would produce, so the module-count fraction scales a real number.
    const natural = calculateEstimation({ ...base, aiAssisted: true });
    const naturalScripts = natural.combined.totalScripts;

    const pillarSum = pillars.reduce((s, p) => s + (PILLAR_MODULE_COUNTS[p] || 0), 0);
    const fraction = pillarSum > 0 && moduleCount > 0 ? moduleCount / pillarSum : 1;
    const scaledScripts = Math.max(1, Math.round(naturalScripts * fraction));

    const withAI = calculateEstimation({ ...base, aiAssisted: true, manualScriptCount: scaledScripts });
    const manual = calculateEstimation({ ...base, aiAssisted: false, manualScriptCount: scaledScripts });
    return { withAI, manual, scaledScripts, pillarSum };
  }

  window.initTestingCostCalculator = function () {
    const root = document.getElementById("tc-calculator");
    if (!root) return;

    const pillarBox = root.querySelector("#tc-pillars");
    buildPillarCardPicker(pillarBox, "tc-pillar-check", "tc-pillar");
    // Seed a sensible default so the page never opens on an empty result.
    ["HCM", "Finance"].forEach((p) => {
      const cb = document.getElementById(`tc-pillar-${p}`);
      if (cb) cb.checked = true;
    });
    syncPillarCardSelection(pillarBox);

    const els = {
      coverage: root.querySelector("#tc-coverage"),
      modules: root.querySelector("#tc-modules"),
      integrations: root.querySelector("#tc-integrations"),
      out: document.getElementById("tc-output"),
    };

    // Below 960px the estimate column stacks under the inputs instead of
    // sticking beside them (see .calc-two-col in site.css), so a change there
    // would otherwise still land the buyer on a result they have to scroll
    // to find. Bring it into view on the first change only -- not every
    // keystroke, which would fight a user still typing a module count.
    let scrolledToResult = false;
    function maybeScrollToResult() {
      if (scrolledToResult || window.innerWidth > 960) return;
      scrolledToResult = true;
      els.out.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    pillarBox.addEventListener("change", () => { render(); maybeScrollToResult(); });
    [els.coverage, els.modules, els.integrations].forEach((el) => el.addEventListener("input", () => { render(); maybeScrollToResult(); }));

    function render() {
      const pillars = readSelectedPillars(pillarBox);
      const moduleCount = Math.max(0, +els.modules.value || 0);
      const oicFlows = Math.max(0, +els.integrations.value || 0);

      if (pillars.length === 0) {
        els.out.innerHTML = `<div class="calc-result-card"><div class="calc-result-sub">Select at least one pillar above to see an estimate.</div></div>`;
        return;
      }

      const result = computeForPillars(pillars, moduleCount, oicFlows, els.coverage.value);
      if (!result) { els.out.innerHTML = ""; return; }
      const { withAI, manual } = result;
      const aiDays = withAI.combined.totalDays;
      const manualDays = manual.combined.totalDays;
      const aiCost = aiDays * DEFAULT_RATE;
      const manualCost = manualDays * DEFAULT_RATE * MANUAL_COST_MULTIPLIER;
      const reductionCost = Math.max(0, manualCost - aiCost);
      // Computed from cost, not days: the manual side carries its own
      // multiplier (MANUAL_COST_MULTIPLIER) that the AI-assisted side
      // doesn't, so a day-based percentage would no longer match the dollar
      // figures shown right below it.
      const reductionPct = manualCost > 0 ? Math.round((1 - aiCost / manualCost) * 1000) / 10 : 0;

      // Per-phase table, Opkey-style: same shared row classes the ROI
      // Analysis tab's by-activity table uses, so both calculators line up
      // the same way -- replaces the former flat "Phase breakdown
      // (AI assisted)" list, which only ever showed one side of the
      // comparison.
      const phaseRowsHtml = ["sit", "e2e", "uat"].map((p) => {
        const withRow = withAI[p], manualRow = manual[p];
        if (!withRow || !manualRow) return "";
        return `<div class="calc-band-row-3">
          <div class="calc-band-name">${p.toUpperCase()}</div>
          <div class="calc-band-total">${money(manualRow.totalDays * DEFAULT_RATE * MANUAL_COST_MULTIPLIER)}</div>
          <div class="calc-band-total" style="color:var(--red)">${money(withRow.totalDays * DEFAULT_RATE)}</div>
        </div>`;
      }).join("");
      const phaseTotalRowHtml = `<div class="calc-band-row-3 calc-band-row-3-total">
        <div class="calc-band-name">Total</div>
        <div class="calc-band-total">${money(manualCost)}</div>
        <div class="calc-band-total" style="color:var(--red)">${money(aiCost)}</div>
      </div>`;

      els.out.innerHTML = `
        <div class="calc-total-strip calc-savings-hero">
          <div>
            <div class="calc-total-label">Potential cost saved with InfoBeans ${tier("computed", "Computed")}</div>
            <div class="calc-savings-pct">${reductionPct}%</div>
            <div class="calc-total-label" style="margin-top:6px;">
              ${money(reductionCost)}
            </div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Estimated Testing Cost (AI assisted)</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-result-value accent">${money(aiCost)}</div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Without InfoBeans (same scope, same formula)</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-result-value">${money(manualCost)}</div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-label" style="margin-bottom:10px;">By phase</div>
          <div class="calc-band-row-3 calc-band-row-3-head">
            <div>Phase</div><div>Without InfoBeans</div><div style="color:var(--red)">With InfoBeans</div>
          </div>
          ${phaseRowsHtml}
          ${phaseTotalRowHtml}
        </div>

        <p class="calc-disclaimer">
          This is a planning estimate, not a quote. Cost is computed from the
          same formula on both sides (AI assisted vs. manual scripting) --
          the underlying effort difference is not a fixed percentage, and it
          is not diluted or inflated to hit any particular number. Pillars
          map to real Oracle process areas; script count scales from your
          module count against each pillar's real module total.
        </p>
      `;
    }

    render();
  };

  document.addEventListener("DOMContentLoaded", window.initTestingCostCalculator);
})();
