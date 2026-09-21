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
 */
(function () {
  function money(n) { return "$" + Math.round(n).toLocaleString("en-US"); }
  function daysFmt(n) { return (Math.round(n * 10) / 10).toLocaleString("en-US"); }
  function tier(cls, label) { return `<span class="tier-badge ${cls}">${label}</span>`; }

  // ── Implementation activities: seeded, editable day bands ──────────────────
  // Seed values are explicitly-labeled planning placeholders (this repo has no
  // prior engagement data to source them from -- see the plan's own note on
  // this). Every row is rendered with its low/high inputs live-editable; the
  // model recalculates from whatever the viewer has in the fields, never the
  // seed silently.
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
      note: "Scales with your personalization count below.", scalesWith: "personalizations" },
    { key: "integrations", label: "Integrations", low: 8, high: 20, withLow: 4, withHigh: 10,
      note: "Scales with your integration count below.", scalesWith: "integrations" },
    { key: "reports", label: "Reports", low: 5, high: 12, withLow: 3, withHigh: 8,
      note: "No effort-days model exists for this in the platform today." },
    { key: "data_migration", label: "Data Migration / Validation", low: 10, high: 25, withLow: 6, withHigh: 15,
      note: "No effort-days model exists for this in the platform today." },
    { key: "platform_setup", label: "Platform / Environment Setup", low: 3, high: 8, withLow: 3, withHigh: 8,
      note: "One-time setup cost — same either way, not an InfoBeans-accelerated activity." },
    { key: "golive", label: "Go-Live / Release Validation", low: 5, high: 10, withLow: 3, withHigh: 6,
      note: "The ongoing Release Validation capability is real; this one-time go-live activity itself has no day-cost model." },
  ];

  function buildScopePicker(container, prefix) {
    const l0Names = Object.keys(TAXONOMY_SUMMARY);
    container.innerHTML = l0Names.map((l0) => {
      const l1s = TAXONOMY_SUMMARY[l0].l1s;
      const rows = Object.keys(l1s).map((l1) => {
        const id = `${prefix}-l1-${l0}-${l1}`.replace(/[^a-zA-Z0-9]/g, "_");
        return `<label class="calc-checkbox-row" for="${id}">
          <input type="checkbox" id="${id}" data-l0="${l0}" data-l1="${l1}" class="${prefix}-l1-check" />
          <span>${l1} <span class="l3-count">(${l1s[l1]} processes)</span></span>
        </label>`;
      }).join("");
      return `<div class="calc-l0-group"><div class="calc-l0-label">${l0}</div>${rows}</div>`;
    }).join("");
  }

  function readScope(container, prefix) {
    const scope = {};
    container.querySelectorAll(`.${prefix}-l1-check:checked`).forEach((cb) => {
      const l0 = cb.dataset.l0, l1 = cb.dataset.l1;
      (scope[l0] = scope[l0] || []).push(l1);
    });
    return scope;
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

    const scopeBox = root.querySelector("#roi-scope");
    buildScopePicker(scopeBox, "roi");
    ["Purchasing", "Payables"].forEach((l1) => {
      const id = `roi-l1-Source to Pay-${l1}`.replace(/[^a-zA-Z0-9]/g, "_");
      const cb = document.getElementById(id);
      if (cb) cb.checked = true;
    });

    root.querySelector("#roi-activity-rows").innerHTML = buildActivityRows();

    const els = {
      payroll: root.querySelector("#roi-payroll"),
      coverage: root.querySelector("#roi-coverage"),
      experience: root.querySelector("#roi-experience"),
      sme: root.querySelector("#roi-sme"),
      rate: root.querySelector("#roi-rate"),
      personalizations: root.querySelector("#roi-personalizations"),
      integrations: root.querySelector("#roi-integrations"),
      phaseSit: root.querySelector("#roi-phase-sit"),
      phaseE2e: root.querySelector("#roi-phase-e2e"),
      phaseUat: root.querySelector("#roi-phase-uat"),
      out: document.getElementById("roi-output"),
    };

    // ── Step navigation (visual grouping only -- every field recalculates
    // live regardless of which step is showing, so nothing is hidden behind
    // "Next"). ──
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

    function setPayrollChecked(on) {
      const cb = scopeBox.querySelector(`.roi-l1-check[data-l0="${PAYROLL_L0}"][data-l1="${PAYROLL_L1}"]`);
      if (cb) cb.checked = on;
    }
    function isPayrollChecked() {
      const cb = scopeBox.querySelector(`.roi-l1-check[data-l0="${PAYROLL_L0}"][data-l1="${PAYROLL_L1}"]`);
      return cb ? cb.checked : false;
    }

    els.payroll.addEventListener("click", () => {
      const nowOn = !els.payroll.classList.contains("on");
      els.payroll.classList.toggle("on", nowOn);
      els.payroll.textContent = nowOn ? "Yes" : "No";
      setPayrollChecked(nowOn);
      render();
    });
    scopeBox.addEventListener("change", (e) => {
      if (e.target.matches(".roi-l1-check")) {
        els.payroll.classList.toggle("on", isPayrollChecked());
        els.payroll.textContent = isPayrollChecked() ? "Yes" : "No";
        render();
      }
    });
    [els.coverage, els.experience, els.sme, els.rate, els.personalizations, els.integrations,
     els.phaseSit, els.phaseE2e, els.phaseUat].forEach((el) => el.addEventListener("input", render));
    root.querySelector("#roi-activity-rows").addEventListener("input", render);

    function currentPhases() {
      const p = [];
      if (els.phaseSit.checked) p.push("sit");
      if (els.phaseE2e.checked) p.push("e2e");
      if (els.phaseUat.checked) p.push("uat");
      return p.length ? p : ["sit"];
    }

    function readBands() {
      const bands = {};
      root.querySelectorAll(".roi-band").forEach((inp) => {
        const key = inp.dataset.key, side = inp.dataset.side;
        (bands[key] = bands[key] || {})[side] = Math.max(0, +inp.value || 0);
      });
      return bands;
    }

    function render() {
      const scope = readScope(scopeBox, "roi");
      if (Object.keys(scope).length === 0) {
        els.out.innerHTML = `<div class="calc-result-card"><div class="calc-result-sub">Select at least one process area in Step 1 to see an estimate.</div></div>`;
        return;
      }
      const rate = Math.max(0, +els.rate.value || 0);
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

      const testBase = {
        selectedScope: scope, phases: currentPhases(),
        coverage: els.coverage.value, teamExperience: els.experience.value, smeAvailability: els.sme.value,
      };
      const testWith = calculateEstimation({ ...testBase, aiAssisted: true });
      const testManual = calculateEstimation({ ...testBase, aiAssisted: false });
      const testDaysWith = testWith.combined.totalDays;
      const testDaysManual = testManual.combined.totalDays;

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
            <div class="calc-band-name">Indicative Cost</div>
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
          InfoBeans engagement yet — while Testing is computed from your actual scope
          selections. Edit any field, including the Implementation bands, and every total
          recalculates.
        </p>
      `;
    }

    render();
  };

  document.addEventListener("DOMContentLoaded", window.initRoiCalculator);
})();
