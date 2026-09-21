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
  function days(n) { return (Math.round(n * 10) / 10).toLocaleString("en-US"); }
  function money(n) { return "$" + Math.round(n).toLocaleString("en-US"); }
  function tier(cls, label) { return `<span class="tier-badge ${cls}">${label}</span>`; }

  // Fixed defaults for the inputs this calculator no longer asks the user for.
  // Each was a real, wired input before simplification -- keeping a sensible,
  // documented default (rather than removing the parameter from the model
  // call) means the underlying computation is unchanged, just not exposed.
  const DEFAULT_EXPERIENCE = "experienced";
  const DEFAULT_SME = "good";
  const DEFAULT_PHASES = ["sit", "e2e", "uat"];
  const DEFAULT_RATE = 160; // same seed as roi-calculator.js's DEFAULT_RATE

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

    pillarBox.addEventListener("change", render);
    [els.coverage, els.modules, els.integrations].forEach((el) => el.addEventListener("input", render));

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
      const { withAI, manual, scaledScripts, pillarSum } = result;
      const aiDays = withAI.combined.totalDays;
      const manualDays = manual.combined.totalDays;
      const reductionPct = manualDays > 0 ? Math.round((1 - aiDays / manualDays) * 1000) / 10 : 0;
      const reductionDays = Math.max(0, manualDays - aiDays);
      const reductionCost = reductionDays * DEFAULT_RATE;

      const phaseRows = ["sit", "e2e", "uat"].map((p) => {
        const r = withAI[p];
        if (!r) return "";
        return `<div class="calc-band-row" style="grid-template-columns:1fr auto;">
          <div class="calc-band-name">${p.toUpperCase()} ${tier("computed", "Computed")}</div>
          <div class="calc-band-total">${days(r.totalDays)} days</div>
        </div>`;
      }).join("");

      els.out.innerHTML = `
        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Estimated Testing Effort (AI-assisted)</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-result-value accent">${days(aiDays)} <span style="font-size:15px;font-weight:400;color:var(--text-2)">person-days</span></div>
          <div class="calc-result-sub">Based on ${scaledScripts} scripts (scaled from your ${moduleCount} of ${pillarSum} real modules across selected pillars)</div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Manual scripting (same scope, same formula)</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-result-value">${days(manualDays)} <span style="font-size:15px;font-weight:400;color:var(--text-2)">person-days</span></div>
        </div>

        <div class="calc-total-strip">
          <div>
            <div class="calc-total-label">Potential effort reduction</div>
            <div class="calc-total-value">${reductionPct}%</div>
          </div>
          <div>
            <div class="calc-total-label">Potential savings, at $${DEFAULT_RATE}/day</div>
            <div class="calc-total-value">${money(reductionCost)}</div>
          </div>
        </div>

        <div class="calc-result-card" style="margin-top:14px;">
          <div class="calc-result-label" style="margin-bottom:10px;">Phase breakdown (AI-assisted)</div>
          ${phaseRows}
        </div>

        <p class="calc-disclaimer">
          This is a planning estimate, not a quote. "Potential effort reduction" is the
          real difference between two runs of the same formula (AI-assisted vs. manual
          scripting) &mdash; it is not a fixed percentage, and it is not diluted or
          inflated to hit any particular number. Pillars map to real Oracle process
          areas; script count scales from your module count against each pillar's real
          module total.
        </p>
      `;
    }

    render();
  };

  document.addEventListener("DOMContentLoaded", window.initTestingCostCalculator);
})();
