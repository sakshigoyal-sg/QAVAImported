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
  function daysFmt(n) { return (Math.round(n * 10) / 10).toLocaleString("en-US"); }
  function tier(cls, label) { return `<span class="tier-badge ${cls}">${label}</span>`; }

  const DEFAULT_EXPERIENCE = "experienced";
  const DEFAULT_SME = "good";
  const DEFAULT_PHASES = ["sit", "e2e", "uat"];
  const DEFAULT_RATE = 160; // same seed as automation-pricing.js's ap-rate default

  // ── Implementation activities: seeded, editable day bands ──────────────────
  const IMPL_ACTIVITIES = [
    { key: "assessment", label: "Assessment / Discovery", low: 8, high: 15, withLow: 3, withHigh: 6,
      note: "Config Workbook Review reads the current tenant and flags gaps." },
    { key: "requirements", label: "Requirements / FDD / Solution Design", low: 15, high: 30, withLow: 5, withHigh: 12,
      note: "FDD Generation drafts a structured first version from requirements." },
    { key: "configuration", label: "Configuration", low: 20, high: 45, withLow: 15, withHigh: 35,
      note: "No InfoBeans capability configures Oracle for you. The team effort is the same either way; the band reflects typical execution time." },
    { key: "config_review", label: "Configuration Review / Validation", low: 10, high: 20, withLow: 2, withHigh: 5,
      note: "Config Workbook Review, directly." },
    { key: "config_migration", label: "Configuration Migration", low: 12, high: 25, withLow: 3, withHigh: 7,
      note: "Config diffing: one workbook version compared against the next." },
    { key: "personalizations", label: "Personalizations / Extensions", low: 5, high: 15, withLow: 2, withHigh: 6,
      note: "Scales with your personalization count in Step 2.", scalesWith: "personalizations" },
    { key: "integrations", label: "Integrations", low: 8, high: 20, withLow: 4, withHigh: 10,
      note: "Scales with your integration count in Step 2.", scalesWith: "integrations" },
    { key: "reports", label: "Reports", low: 5, high: 12, withLow: 3, withHigh: 8,
      note: "No effort-days model exists for this in the platform today." },
    { key: "data_migration", label: "Data Migration / Validation", low: 10, high: 25, withLow: 6, withHigh: 15,
      note: "No effort-days model exists for this in the platform today." },
    { key: "platform_setup", label: "Platform / Environment Setup", low: 3, high: 8, withLow: 3, withHigh: 8,
      note: "A one time setup cost, the same either way. InfoBeans doesn't speed this up." },
    { key: "golive", label: "Go live and release validation", low: 5, high: 10, withLow: 3, withHigh: 6,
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

      let implLow = 0, implHigh = 0, implWithLow = 0, implWithHigh = 0;
      const savingRows = [];
      const implRowsHtml = IMPL_ACTIVITIES.map((a) => {
        const b = scaledBand(a);
        implLow += b.low; implHigh += b.high; implWithLow += b.withLow; implWithHigh += b.withHigh;
        const mid = (b.low + b.high) / 2, midWith = (b.withLow + b.withHigh) / 2;
        savingRows.push({ label: a.label, pct: mid > 0 ? Math.round((1 - midWith / mid) * 100) : 0 });
        return `<div class="calc-band-row-3">
          <div class="calc-band-name">${a.label}</div>
          <div class="calc-band-total">${b.low}–${b.high}d</div>
          <div class="calc-band-total" style="color:var(--red)">${b.withLow}–${b.withHigh}d</div>
        </div>`;
      }).join("");
      const implTotalRowHtml = `<div class="calc-band-row-3 calc-band-row-3-total">
        <div class="calc-band-name">Total</div>
        <div class="calc-band-total">${implLow}–${implHigh}d</div>
        <div class="calc-band-total" style="color:var(--red)">${implWithLow}–${implWithHigh}d</div>
      </div>`;

      const testing = computeTesting(pillars, moduleCount, intCount, els.coverage.value);
      if (!testing) { els.out.innerHTML = ""; return; }
      const testDaysWith = testing.withAI.combined.totalDays;
      const testDaysManual = testing.manual.combined.totalDays;

      const totalLow = implLow + testDaysManual;
      const totalHigh = implHigh + testDaysManual;
      const totalWithLow = implWithLow + testDaysWith;
      const totalWithHigh = implWithHigh + testDaysWith;

      const effortReducedLow = totalLow - totalWithHigh;
      const effortReducedHigh = totalHigh - totalWithLow;
      const costImpactLow = effortReducedLow * rate;
      const costImpactHigh = effortReducedHigh * rate;

      // Headline metric: one percentage, from the midpoint of each range, so
      // the buyer sees "the point of this" before any table. Still labeled
      // illustrative -- the testing half is computed, the implementation
      // half is a seeded assumption, and this number blends both.
      const midManual = (totalLow + totalHigh) / 2;
      const midWith = (totalWithLow + totalWithHigh) / 2;
      const pctSaved = midManual > 0 ? Math.max(0, Math.round((1 - midWith / midManual) * 100)) : 0;

      const testPct = testDaysManual > 0 ? Math.round((1 - testDaysWith / testDaysManual) * 100) : 0;
      const savingsListHtml = savingRows
        .concat([{ label: "Testing (computed)", pct: testPct }])
        .map((r) => `<li><span>${r.label}</span><strong>${r.pct}%</strong></li>`).join("");

      els.out.innerHTML = `
        <div class="calc-total-strip calc-savings-hero">
          <div>
            <div class="calc-total-label">Potential effort saved with InfoBeans</div>
            <div class="calc-savings-pct">${pctSaved}%</div>
            <div class="calc-total-label" style="margin-top:6px;">
              ${daysFmt(Math.max(0, effortReducedLow))}–${daysFmt(Math.max(0, effortReducedHigh))} days,
              ${money(Math.max(0, costImpactLow))}–${money(Math.max(0, costImpactHigh))} at $${rate}/day
            </div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head"><span class="calc-result-label">Total</span></div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Total Implementation Effort</div>
            <div class="calc-band-total">${daysFmt(implLow)}–${daysFmt(implHigh)}d</div>
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Total Testing Effort ${tier("computed", "Computed")}</div>
            <div class="calc-band-total">${daysFmt(testDaysManual)}d</div>
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Total Implementation + Testing</div>
            <div class="calc-band-total">${daysFmt(totalLow)}–${daysFmt(totalHigh)}d</div>
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Indicative cost, $${rate}/day rate</div>
            <div class="calc-band-total">${money(totalLow * rate)}–${money(totalHigh * rate)}</div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Testing Effort</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">AI assisted (this platform)</div>
            <div class="calc-band-total">${daysFmt(testDaysWith)}d</div>
          </div>
          <div class="calc-band-row-2">
            <div class="calc-band-name">Manual scripting</div>
            <div class="calc-band-total">${daysFmt(testDaysManual)}d</div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-label" style="margin-bottom:10px;">Implementation Effort, by activity</div>
          <div class="calc-band-row-3 calc-band-row-3-head">
            <div>Activity</div><div>Without InfoBeans</div><div style="color:var(--red)">With InfoBeans</div>
          </div>
          ${implRowsHtml}
          ${implTotalRowHtml}
        </div>

        <details class="calc-result-card calc-method">
          <summary class="calc-result-label" style="cursor:pointer">How this is calculated</summary>
          <ol class="calc-method-list">
            <li>Each implementation activity has a planning band in days, without and with InfoBeans. Personalizations above 20 and integrations above 5 widen the relevant band.</li>
            <li>Testing is computed from your pillars and modules using the same estimation engine as the Testing Cost calculator, once with AI assisted scripting and once manual.</li>
            <li>Totals are the plain sum of the rows above, on both sides, with nothing left out of one column and kept in the other.</li>
            <li>The headline percentage compares the midpoint of the without range to the midpoint of the with range. Cost is days multiplied by the day rate shown.</li>
          </ol>
          <div class="calc-result-label" style="margin:14px 0 6px">Saving by activity (midpoint)</div>
          <ul class="calc-method-savings">${savingsListHtml}</ul>
          <p class="calc-help">Activities where InfoBeans does not change the work, such as Platform / Environment Setup, show 0% on purpose.</p>
        </details>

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
