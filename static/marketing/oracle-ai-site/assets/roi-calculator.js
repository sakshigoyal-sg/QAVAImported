/**
 * Oracle Implementation & Testing Effort Calculator -- client-side only.
 *
 * Testing section reuses estimation-model.js's calculateEstimation() (the same
 * faithful port of core/estimation_engine.py used by the Testing Cost Calculator)
 * -- COMPUTED. Every implementation-lifecycle activity (Assessment, FDD,
 * Configuration, Integrations, etc.) has no equivalent effort-days model
 * anywhere in this repo (confirmed during planning), so each ships as a
 * fixed, seeded day-band -- ASSUMPTION, never disguised as derived. Every
 * number in the output is still tagged with its tier badge, even though the
 * headline percentage blends both tiers (see the render() comment below).
 *
 * Simplified 2026-09-21: scope picker is now pillars + module count (same
 * mechanism as testing-cost-calculator.js, via estimation-model.js's
 * pillarsToScope()), and team experience / SME availability / test phases /
 * day rate are no longer asked -- each uses a fixed, documented default
 * instead (see DEFAULT_* below), same rationale as the Testing Cost
 * Calculator's own simplification.
 *
 * Redesigned again same day, on direct feedback that the raw editable
 * day-band table (a former Step 3, "Cost Assumptions") asked a buyer to
 * self-report per-activity effort estimates they don't have -- exactly the
 * kind of friction that makes someone leave the page instead of finishing.
 * IMPL_ACTIVITIES' seeded bands are now fixed inputs to the calculation
 * (still clearly an ASSUMPTION, still not disguised as computed), and the
 * result now leads with one headline percentage -- "the point of doing this
 * at all" -- rather than asking the buyer to read a table of two effort
 * ranges and do that subtraction themselves.
 */
(function () {
  function money(n) { return "$" + Math.round(n).toLocaleString("en-US"); }
  function tier(cls, label) { return `<span class="tier-badge ${cls}">${label}</span>`; }

  // Changed 2026-11-26 from "experienced"/"good" on direct feedback that the
  // result read low -- see testing-cost-calculator.js's matching comment.
  // Same defaults as that calculator; change both together.
  const DEFAULT_EXPERIENCE = "new";
  const DEFAULT_SME = "limited";
  const DEFAULT_PHASES = ["sit", "e2e", "uat"];
  // $480/day = $60/hour on an 8-hour day. Same seed as testing-cost-calculator.js's
  // DEFAULT_RATE; change both together. Not shown in the UI (2026-11-26,
  // direct feedback) -- only the resulting dollar figures are.
  const DEFAULT_RATE = 480;
  // The "Without InfoBeans" / manual testing side is priced at a further
  // 2.5x on top of the day rate (2026-11-26, direct feedback that the manual
  // figure read low) -- manual scripting in practice carries overhead the
  // base per-script timing doesn't capture (rework, coordination, senior
  // review). Applies only to the manual dollar conversion, never to the
  // underlying days or to the AI-assisted side. Same value as
  // testing-cost-calculator.js's MANUAL_COST_MULTIPLIER; change together.
  const MANUAL_COST_MULTIPLIER = 2.5;
  // Implementation cost priced at a further 3x on top of the day rate
  // (2026-11-26, direct feedback that the total project implementation
  // figure read low) -- models a fuller program cost (license/infra
  // pass-through, contingency, non-labor spend) on top of the labor
  // estimate. Applied equally to "without" and "with" on each activity, so
  // the reduction ratio per activity is unchanged. Excluded (same
  // feedback) from the lighter-weight activities -- Assessment/Discovery
  // and Requirements/FDD/Solution Design -- where a 3x program-cost
  // loading doesn't make sense for what is substantially a document/review
  // task; see IMPL_ACTIVITIES' per-entry `noCostMultiplier` flag.
  const IMPL_COST_MULTIPLIER = 3;

  // ── Implementation activities: seeded, editable day bands ──────────────────
  // Bands doubled 2026-11-26 (direct feedback that totals read low): the
  // original bands priced one resource's elapsed days per activity, but a
  // real Oracle Fusion implementation runs each activity with more than one
  // role in parallel (functional + technical + PM time, not just a single
  // analyst's calendar). Doubling approximates total cross-role effort
  // instead of one thread's days. Still a seeded ASSUMPTION, not computed --
  // the ratio between "without" and "with" is unchanged.
  const IMPL_ACTIVITIES = [
    { key: "assessment", label: "Assessment / Discovery", low: 16, high: 30, withLow: 6, withHigh: 12,
      note: "Config Workbook Review reads the current tenant and flags gaps.", noCostMultiplier: true },
    { key: "requirements", label: "Requirements / FDD / Solution Design", low: 30, high: 60, withLow: 10, withHigh: 24,
      note: "FDD Generation drafts a structured first version from requirements.", noCostMultiplier: true },
    { key: "configuration", label: "Configuration", low: 40, high: 90, withLow: 30, withHigh: 70,
      note: "No InfoBeans capability configures Oracle for you. The team effort is the same either way; the band reflects typical execution time." },
    { key: "config_review", label: "Configuration Review / Validation", low: 20, high: 40, withLow: 4, withHigh: 10,
      note: "Config Workbook Review, directly." },
    { key: "config_migration", label: "Configuration Migration", low: 24, high: 50, withLow: 6, withHigh: 14,
      note: "Config diffing: one workbook version compared against the next." },
    { key: "personalizations", label: "Personalizations / Extensions", low: 10, high: 30, withLow: 4, withHigh: 12,
      note: "Scales with your personalization count in Step 2.", scalesWith: "personalizations" },
    { key: "integrations", label: "Integrations", low: 16, high: 40, withLow: 8, withHigh: 20,
      note: "Scales with your integration count in Step 2.", scalesWith: "integrations" },
    { key: "reports", label: "Reports", low: 10, high: 24, withLow: 6, withHigh: 16,
      note: "No effort-days model exists for this in the platform today." },
    { key: "data_migration", label: "Data Migration / Validation", low: 20, high: 50, withLow: 12, withHigh: 30,
      note: "No effort-days model exists for this in the platform today." },
    { key: "platform_setup", label: "Platform / Environment Setup", low: 6, high: 16, withLow: 6, withHigh: 16,
      note: "A one time setup cost, the same either way. InfoBeans doesn't speed this up." },
    { key: "golive", label: "Go live and release validation", low: 10, high: 20, withLow: 6, withHigh: 12,
      note: "The ongoing Release Validation capability is real; this one time go-live activity itself has no day-cost model." },
  ];

  function readSelectedPillars(container) {
    return Array.from(container.querySelectorAll(".roi-pillar-check:checked")).map((cb) => cb.dataset.pillar);
  }

  function computeTesting(pillars, moduleCount, oicFlows, coverage) {
    const scope = pillarsToScope(pillars);
    if (Object.keys(scope).length === 0) return null;

    const base = {
      selectedScope: scope, phases: DEFAULT_PHASES, coverage, oicFlows,
      teamExperience: DEFAULT_EXPERIENCE, smeAvailability: DEFAULT_SME,
    };
    const natural = calculateEstimation({ ...base, aiAssisted: true });
    const pillarSum = pillars.reduce((s, p) => s + (PILLAR_MODULE_COUNTS[p] || 0), 0);
    const fraction = pillarSum > 0 && moduleCount > 0 ? moduleCount / pillarSum : 1;
    const scaledScripts = Math.max(1, Math.round(natural.combined.totalScripts * fraction));

    const withAI = calculateEstimation({ ...base, aiAssisted: true, manualScriptCount: scaledScripts });
    const manual = calculateEstimation({ ...base, aiAssisted: false, manualScriptCount: scaledScripts });
    return { withAI, manual };
  }

  window.initRoiCalculator = function () {
    const root = document.getElementById("roi-calculator");
    if (!root) return;

    const pillarBox = root.querySelector("#roi-pillars");
    buildPillarCardPicker(pillarBox, "roi-pillar-check", "roi-pillar");
    ["HCM", "Finance"].forEach((p) => { const cb = document.getElementById(`roi-pillar-${p}`); if (cb) cb.checked = true; });
    syncPillarCardSelection(pillarBox);

    const els = {
      coverage: root.querySelector("#roi-coverage"),
      modules: root.querySelector("#roi-modules"),
      personalizations: root.querySelector("#roi-personalizations"),
      integrations: root.querySelector("#roi-integrations"),
      out: document.getElementById("roi-output"),
    };

    // ── Step navigation (visual grouping only -- every field recalculates
    // live regardless of which step is showing). ──
    const steps = Array.from(root.querySelectorAll(".calc-step"));
    const pills = Array.from(root.querySelectorAll(".calc-step-pill"));
    let current = 0;
    function showStep(i) {
      current = Math.max(0, Math.min(steps.length - 1, i));
      steps.forEach((s, idx) => s.classList.toggle("active", idx === current));
      pills.forEach((p, idx) => {
        p.classList.toggle("current", idx === current);
        p.classList.toggle("done", idx < current);
      });
      root.querySelector("#roi-prev").style.visibility = current === 0 ? "hidden" : "visible";
      root.querySelector("#roi-next").textContent = current === steps.length - 1 ? "Done" : "Next";
    }
    root.querySelector("#roi-prev").addEventListener("click", () => showStep(current - 1));
    root.querySelector("#roi-next").addEventListener("click", () => {
      if (current === steps.length - 1) { document.getElementById("roi-output").scrollIntoView({ behavior: "smooth" }); return; }
      showStep(current + 1);
    });
    pills.forEach((p, idx) => p.addEventListener("click", () => showStep(idx)));
    showStep(0);

    pillarBox.addEventListener("change", render);
    [els.coverage, els.modules, els.personalizations, els.integrations].forEach((el) => el.addEventListener("input", render));

    function render() {
      const pillars = readSelectedPillars(pillarBox);
      if (pillars.length === 0) {
        els.out.innerHTML = `<div class="calc-result-card"><div class="calc-result-sub">Select at least one pillar in Step 1 to see an estimate.</div></div>`;
        return;
      }
      const moduleCount = Math.max(0, +els.modules.value || 0);
      const rate = DEFAULT_RATE;
      const persCount = Math.max(0, +els.personalizations.value || 0);
      const intCount = Math.max(0, +els.integrations.value || 0);

      // Personalizations/integrations counts nudge the relevant band upward
      // past a threshold -- transparent, documented, still an ASSUMPTION (no
      // per-unit formula exists), never presented as computed. Bands
      // themselves are the fixed seeded values from IMPL_ACTIVITIES -- no
      // longer user-editable (removed 2026-09-21: asking a buyer to
      // self-report per-activity day ranges was friction, not information).
      function scaledBand(a) {
        let { low, high, withLow, withHigh } = a;
        if (a.scalesWith === "personalizations" && persCount > 20) {
          const bump = Math.ceil((persCount - 20) / 10);
          low += bump; high += bump; withLow += Math.ceil(bump * 0.4); withHigh += Math.ceil(bump * 0.4);
        }
        if (a.scalesWith === "integrations" && intCount > 5) {
          const bump = (intCount - 5) * 2;
          low += bump; high += bump; withLow += Math.ceil(bump * 0.4); withHigh += Math.ceil(bump * 0.4);
        }
        return { low, high, withLow, withHigh };
      }

      // Single point figures, not ranges (2026-11-26, direct feedback) -- the
      // midpoint of each seeded band stands in for the band itself.
      let implCost = 0, implWithCost = 0;
      const implRowsHtml = IMPL_ACTIVITIES.map((a) => {
        const b = scaledBand(a);
        const activityRate = rate * (a.noCostMultiplier ? 1 : IMPL_COST_MULTIPLIER);
        const mid = (b.low + b.high) / 2, midWith = (b.withLow + b.withHigh) / 2;
        const cost = mid * activityRate, costWith = midWith * activityRate;
        implCost += cost; implWithCost += costWith;
        return `<div class="calc-band-row-3">
          <div class="calc-band-name">${a.label}</div>
          <div class="calc-band-total">${money(cost)}</div>
          <div class="calc-band-total" style="color:var(--red)">${money(costWith)}</div>
        </div>`;
      }).join("");
      const implTotalRowHtml = `<div class="calc-band-row-3 calc-band-row-3-total">
        <div class="calc-band-name">Total</div>
        <div class="calc-band-total">${money(implCost)}</div>
        <div class="calc-band-total" style="color:var(--red)">${money(implWithCost)}</div>
      </div>`;

      const testing = computeTesting(pillars, moduleCount, intCount, els.coverage.value);
      if (!testing) { els.out.innerHTML = ""; return; }
      const testCostWith = testing.withAI.combined.totalDays * rate;
      const testCostManual = testing.manual.combined.totalDays * rate * MANUAL_COST_MULTIPLIER;

      const totalCost = implCost + testCostManual;
      const totalWithCost = implWithCost + testCostWith;
      const costSaved = Math.max(0, totalCost - totalWithCost);
      const pctSaved = totalCost > 0 ? Math.max(0, Math.round((1 - totalWithCost / totalCost) * 100)) : 0;

      els.out.innerHTML = `
        <div class="calc-total-strip calc-savings-hero">
          <div>
            <div class="calc-total-label">Potential cost saved with InfoBeans</div>
            <div class="calc-savings-pct">${pctSaved}%</div>
            <div class="calc-total-label" style="margin-top:6px;">
              ${money(costSaved)}
            </div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head"><span class="calc-result-label">Total</span></div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Total Implementation Cost</div>
            <div class="calc-band-total">${money(implCost)}</div>
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Total Testing Cost ${tier("computed", "Computed")}</div>
            <div class="calc-band-total">${money(testCostManual)}</div>
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Total Implementation + Testing Cost</div>
            <div class="calc-band-total">${money(totalCost)}</div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Testing Cost</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">AI assisted (this platform)</div>
            <div class="calc-band-total">${money(testCostWith)}</div>
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Manual scripting</div>
            <div class="calc-band-total">${money(testCostManual)}</div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-label" style="margin-bottom:10px;">Implementation Cost, by activity</div>
          <div class="calc-band-row-3 calc-band-row-3-head">
            <div>Activity</div><div>Without InfoBeans</div><div style="color:var(--red)">With InfoBeans</div>
          </div>
          ${implRowsHtml}
          ${implTotalRowHtml}
        </div>

        <p class="calc-disclaimer">
          This is a planning estimate, not a quote. Testing is computed from your pillar
          and module selections. Implementation uses seeded planning assumptions per
          activity, not sourced from a prior InfoBeans engagement yet. Talk to us for a
          scoped estimate against your real requirements.
        </p>
      `;
    }

    render();
  };

  document.addEventListener("DOMContentLoaded", window.initRoiCalculator);
})();
