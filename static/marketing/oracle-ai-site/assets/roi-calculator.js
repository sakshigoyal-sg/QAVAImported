/**
 * Oracle Implementation & Testing Effort Calculator -- client-side only.
 *
 * Testing section reuses estimation-model.js's calculateEstimation() (the same
 * faithful port of core/estimation_engine.py used by the Testing Cost Calculator)
 * -- COMPUTED. Every implementation-lifecycle activity (Assessment, FDD,
 * Configuration, Integrations, etc.) has no equivalent effort-days model
 * anywhere in this repo (confirmed during planning), so each ships as an
 * editable day-band, seeded but never disguised as derived -- ASSUMPTION.
 * Results never blend the two tiers into one unlabeled number.
 *
 * Simplified 2026-09-21: scope picker is now pillars + module count (same
 * mechanism as testing-cost-calculator.js, via estimation-model.js's
 * pillarsToScope()), and team experience / SME availability / test phases /
 * day rate are no longer asked -- each uses a fixed, documented default
 * instead (see DEFAULT_* below), same rationale as the Testing Cost
 * Calculator's own simplification.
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
      note: "No InfoBeans capability configures Oracle for you — same team effort either way, band reflects typical execution time." },
    { key: "config_review", label: "Configuration Review / Validation", low: 10, high: 20, withLow: 2, withHigh: 5,
      note: "Config Workbook Review, directly." },
    { key: "config_migration", label: "Configuration Migration", low: 12, high: 25, withLow: 3, withHigh: 7,
      note: "Config Diffing — one workbook version compared against the next." },
    { key: "personalizations", label: "Personalizations / Extensions", low: 5, high: 15, withLow: 2, withHigh: 6,
      note: "Scales with your personalization count in Step 2.", scalesWith: "personalizations" },
    { key: "integrations", label: "Integrations", low: 8, high: 20, withLow: 4, withHigh: 10,
      note: "Scales with your integration count in Step 2.", scalesWith: "integrations" },
    { key: "reports", label: "Reports", low: 5, high: 12, withLow: 3, withHigh: 8,
      note: "No effort-days model exists for this in the platform today." },
    { key: "data_migration", label: "Data Migration / Validation", low: 10, high: 25, withLow: 6, withHigh: 15,
      note: "No effort-days model exists for this in the platform today." },
    { key: "platform_setup", label: "Platform / Environment Setup", low: 3, high: 8, withLow: 3, withHigh: 8,
      note: "One-time setup cost — same either way, not an InfoBeans-accelerated activity." },
    { key: "golive", label: "Go-Live / Release Validation", low: 5, high: 10, withLow: 3, withHigh: 6,
      note: "The ongoing Release Validation capability is real; this one-time go-live activity itself has no day-cost model." },
  ];

  function pillarLabel(p) {
    return `${p} <span class="l3-count">(maps to ${PILLAR_TO_L0[p]}, ${PILLAR_MODULE_COUNTS[p]} real modules)</span>`;
  }

  function buildPillarPicker(container) {
    container.innerHTML = Object.keys(PILLAR_TO_L0).map((p) => {
      const id = `roi-pillar-${p}`;
      return `<label class="calc-checkbox-row" for="${id}">
        <input type="checkbox" id="${id}" data-pillar="${p}" class="roi-pillar-check" />
        <span>${pillarLabel(p)}</span>
      </label>`;
    }).join("");
  }

  function readSelectedPillars(container) {
    return Array.from(container.querySelectorAll(".roi-pillar-check:checked")).map((cb) => cb.dataset.pillar);
  }

  function computeTesting(pillars, moduleCount, payrollOn, coverage) {
    const scope = pillarsToScope(pillars);
    if (payrollOn) {
      const l1s = scope[PAYROLL_L0] || (scope[PAYROLL_L0] = []);
      if (!l1s.includes(PAYROLL_L1)) l1s.push(PAYROLL_L1);
    }
    if (Object.keys(scope).length === 0) return null;

    const base = {
      selectedScope: scope, phases: DEFAULT_PHASES, coverage,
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

  function buildActivityRows() {
    return IMPL_ACTIVITIES.map((a) => `
      <div class="calc-band-row" style="grid-template-columns: 1.4fr 1fr 1fr;">
        <div class="calc-band-name">${a.label}<br /><span class="calc-help" style="margin:0;">${a.note}</span></div>
        <div class="calc-band-inputs">
          Without:
          <input type="number" class="roi-band" data-key="${a.key}" data-side="low" value="${a.low}" min="0" />&ndash;
          <input type="number" class="roi-band" data-key="${a.key}" data-side="high" value="${a.high}" min="0" />d
        </div>
        <div class="calc-band-inputs">
          With InfoBeans:
          <input type="number" class="roi-band" data-key="${a.key}" data-side="withLow" value="${a.withLow}" min="0" />&ndash;
          <input type="number" class="roi-band" data-key="${a.key}" data-side="withHigh" value="${a.withHigh}" min="0" />d
        </div>
      </div>`).join("");
  }

  window.initRoiCalculator = function () {
    const root = document.getElementById("roi-calculator");
    if (!root) return;

    const pillarBox = root.querySelector("#roi-pillars");
    buildPillarPicker(pillarBox);
    ["HCM", "Finance"].forEach((p) => { const cb = document.getElementById(`roi-pillar-${p}`); if (cb) cb.checked = true; });

    root.querySelector("#roi-activity-rows").innerHTML = buildActivityRows();

    const els = {
      payroll: root.querySelector("#roi-payroll"),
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

    function isPayrollOn() { return els.payroll.classList.contains("on"); }
    els.payroll.addEventListener("click", () => {
      const nowOn = !isPayrollOn();
      els.payroll.classList.toggle("on", nowOn);
      els.payroll.textContent = nowOn ? "Yes" : "No";
      if (nowOn) { const cb = document.getElementById("roi-pillar-HCM"); if (cb) cb.checked = true; }
      render();
    });
    pillarBox.addEventListener("change", render);
    [els.coverage, els.modules, els.personalizations, els.integrations].forEach((el) => el.addEventListener("input", render));
    root.querySelector("#roi-activity-rows").addEventListener("input", render);

    function readBands() {
      const bands = {};
      root.querySelectorAll(".roi-band").forEach((inp) => {
        const key = inp.dataset.key, side = inp.dataset.side;
        (bands[key] = bands[key] || {})[side] = Math.max(0, +inp.value || 0);
      });
      return bands;
    }

    function render() {
      const pillars = readSelectedPillars(pillarBox);
      if (pillars.length === 0) {
        els.out.innerHTML = `<div class="calc-result-card"><div class="calc-result-sub">Select at least one pillar in Step 1 to see an estimate.</div></div>`;
        return;
      }
      const moduleCount = Math.max(0, +els.modules.value || 0);
      const rate = DEFAULT_RATE;
      const bands = readBands();
      const persCount = Math.max(0, +els.personalizations.value || 0);
      const intCount = Math.max(0, +els.integrations.value || 0);

      // Personalizations/integrations counts nudge the relevant band upward
      // past a threshold -- transparent, documented, still an ASSUMPTION (no
      // per-unit formula exists), never presented as computed.
      function scaledBand(a) {
        let { low, high, withLow, withHigh } = bands[a.key];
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
      const implRowsHtml = IMPL_ACTIVITIES.map((a) => {
        const b = scaledBand(a);
        implLow += b.low; implHigh += b.high; implWithLow += b.withLow; implWithHigh += b.withHigh;
        return `<div class="calc-band-row" style="grid-template-columns:1fr auto auto;">
          <div class="calc-band-name">${a.label} ${tier("assumption", "Assumption")}</div>
          <div class="calc-band-total">${b.low}–${b.high}d</div>
          <div class="calc-band-total" style="color:var(--red)">${b.withLow}–${b.withHigh}d</div>
        </div>`;
      }).join("");

      const testing = computeTesting(pillars, moduleCount, isPayrollOn(), els.coverage.value);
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

      els.out.innerHTML = `
        <div class="calc-result-card">
          <div class="calc-result-label" style="margin-bottom:10px;">Implementation Effort ${tier("assumption", "Assumption — editable")}</div>
          <div class="calc-band-row" style="grid-template-columns:1fr auto auto;font-weight:600;color:var(--text-2);font-size:11.5px;text-transform:uppercase;letter-spacing:.04em;">
            <div>Activity</div><div>Current / traditional</div><div style="color:var(--red)">Potential InfoBeans-assisted</div>
          </div>
          ${implRowsHtml}
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Testing Effort</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-band-row" style="grid-template-columns:1fr auto;">
            <div class="calc-band-name">AI-assisted (this platform)</div>
            <div class="calc-band-total">${daysFmt(testDaysWith)}d</div>
          </div>
          <div class="calc-band-row" style="grid-template-columns:1fr auto;">
            <div class="calc-band-name">Manual scripting</div>
            <div class="calc-band-total">${daysFmt(testDaysManual)}d</div>
          </div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head"><span class="calc-result-label">Total</span></div>
          <div class="calc-band-row" style="grid-template-columns:1fr auto;">
            <div class="calc-band-name">Total Implementation Effort ${tier("assumption", "Assumption")}</div>
            <div class="calc-band-total">${daysFmt(implLow)}–${daysFmt(implHigh)}d</div>
          </div>
          <div class="calc-band-row" style="grid-template-columns:1fr auto;">
            <div class="calc-band-name">Total Testing Effort ${tier("computed", "Computed")}</div>
            <div class="calc-band-total">${daysFmt(testDaysManual)}d</div>
          </div>
          <div class="calc-band-row" style="grid-template-columns:1fr auto;">
            <div class="calc-band-name">Total Implementation + Testing</div>
            <div class="calc-band-total">${daysFmt(totalLow)}–${daysFmt(totalHigh)}d</div>
          </div>
          <div class="calc-band-row" style="grid-template-columns:1fr auto;">
            <div class="calc-band-name">Indicative Cost <span class="calc-help" style="display:inline;">(at $${rate}/day)</span></div>
            <div class="calc-band-total">${money(totalLow * rate)}–${money(totalHigh * rate)}</div>
          </div>
        </div>

        <div class="calc-total-strip" style="flex-direction:column;align-items:stretch;gap:14px;">
          <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px;">
            <div>
              <div class="calc-total-label">InfoBeans AI Impact ${tier("impact", "Computed (testing) + Illustrative (implementation)")}</div>
              <div class="calc-total-value">${daysFmt(Math.max(0, effortReducedLow))}–${daysFmt(Math.max(0, effortReducedHigh))} days</div>
            </div>
            <div>
              <div class="calc-total-label">Potential cost impact</div>
              <div class="calc-total-value">${money(Math.max(0, costImpactLow))}–${money(Math.max(0, costImpactHigh))}</div>
            </div>
          </div>
          <div style="font-size:11.5px;color:rgba(255,255,255,.65);">
            Illustrative planning scenario. The Testing portion of this reduction is real
            (same formula, AI-assisted vs. manual). The Implementation portion comes from
            the editable assumption bands above, not an independently validated model.
          </div>
        </div>

        <p class="calc-disclaimer">
          This is a planning estimate, not a quote. Every Implementation row above is an
          editable assumption with a seeded starting range — not sourced from a prior
          InfoBeans engagement yet — while Testing is computed from your pillar and
          module selections. Edit any field and every total recalculates.
        </p>
      `;
    }

    render();
  };

  document.addEventListener("DOMContentLoaded", window.initRoiCalculator);
})();
