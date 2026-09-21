/**
 * Oracle Testing Cost Calculator -- client-side only, no API calls.
 * Every input here changes the computed result via estimation-model.js's
 * faithful port of core/estimation_engine.py::calculate_estimation().
 */
(function () {
  function money(n) { return "$" + Math.round(n).toLocaleString("en-US"); }
  function days(n) { return (Math.round(n * 10) / 10).toLocaleString("en-US"); }

  function buildScopePicker(container) {
    const l0Names = Object.keys(TAXONOMY_SUMMARY);
    container.innerHTML = l0Names.map((l0) => {
      const l1s = TAXONOMY_SUMMARY[l0].l1s;
      const rows = Object.keys(l1s).map((l1) => {
        const id = `tc-l1-${l0}-${l1}`.replace(/[^a-zA-Z0-9]/g, "_");
        return `<label class="calc-checkbox-row" for="${id}">
          <input type="checkbox" id="${id}" data-l0="${l0}" data-l1="${l1}" class="tc-l1-check" />
          <span>${l1} <span class="l3-count">(${l1s[l1]} processes)</span></span>
        </label>`;
      }).join("");
      return `<div class="calc-l0-group"><div class="calc-l0-label">${l0}</div>${rows}</div>`;
    }).join("");
  }

  function readScope(container) {
    const scope = {};
    container.querySelectorAll(".tc-l1-check:checked").forEach((cb) => {
      const l0 = cb.dataset.l0, l1 = cb.dataset.l1;
      (scope[l0] = scope[l0] || []).push(l1);
    });
    return scope;
  }

  function setPayrollChecked(container, on) {
    const cb = container.querySelector(`.tc-l1-check[data-l0="${PAYROLL_L0}"][data-l1="${PAYROLL_L1}"]`);
    if (cb) cb.checked = on;
  }

  function isPayrollChecked(container) {
    const cb = container.querySelector(`.tc-l1-check[data-l0="${PAYROLL_L0}"][data-l1="${PAYROLL_L1}"]`);
    return cb ? cb.checked : false;
  }

  function tier(cls, label) { return `<span class="tier-badge ${cls}">${label}</span>`; }

  window.initTestingCostCalculator = function () {
    const root = document.getElementById("tc-calculator");
    if (!root) return;

    const scopeBox = root.querySelector("#tc-scope");
    buildScopePicker(scopeBox);
    // Seed a sensible default so the page never opens on an empty/zero result.
    ["Purchasing", "Payables"].forEach((l1) => {
      const id = `tc-l1-Source to Pay-${l1}`.replace(/[^a-zA-Z0-9]/g, "_");
      const cb = document.getElementById(id);
      if (cb) cb.checked = true;
    });

    const els = {
      payroll: root.querySelector("#tc-payroll"),
      coverage: root.querySelector("#tc-coverage"),
      experience: root.querySelector("#tc-experience"),
      sme: root.querySelector("#tc-sme"),
      rate: root.querySelector("#tc-rate"),
      phaseSit: root.querySelector("#tc-phase-sit"),
      phaseE2e: root.querySelector("#tc-phase-e2e"),
      phaseUat: root.querySelector("#tc-phase-uat"),
      out: document.getElementById("tc-output"), // lives outside #tc-calculator, in its own result section
    };

    els.payroll.addEventListener("click", () => {
      const nowOn = !els.payroll.classList.contains("on");
      els.payroll.classList.toggle("on", nowOn);
      els.payroll.textContent = nowOn ? "Yes" : "No";
      setPayrollChecked(scopeBox, nowOn);
      render();
    });

    scopeBox.addEventListener("change", (e) => {
      if (e.target.matches(".tc-l1-check")) {
        els.payroll.classList.toggle("on", isPayrollChecked(scopeBox));
        els.payroll.textContent = isPayrollChecked(scopeBox) ? "Yes" : "No";
        render();
      }
    });

    [els.coverage, els.experience, els.sme, els.rate, els.phaseSit, els.phaseE2e, els.phaseUat]
      .forEach((el) => el.addEventListener("input", render));

    function currentPhases() {
      const p = [];
      if (els.phaseSit.checked) p.push("sit");
      if (els.phaseE2e.checked) p.push("e2e");
      if (els.phaseUat.checked) p.push("uat");
      return p.length ? p : ["sit"];
    }

    function render() {
      const scope = readScope(scopeBox);
      const phases = currentPhases();
      const rate = Math.max(0, +els.rate.value || 0);

      if (Object.keys(scope).length === 0) {
        els.out.innerHTML = `<div class="calc-result-card"><div class="calc-result-sub">Select at least one process area above to see an estimate.</div></div>`;
        return;
      }

      const base = {
        selectedScope: scope, phases,
        coverage: els.coverage.value, teamExperience: els.experience.value,
        smeAvailability: els.sme.value,
      };
      const withAI = calculateEstimation({ ...base, aiAssisted: true });
      const manual = calculateEstimation({ ...base, aiAssisted: false });

      const aiDays = withAI.combined.totalDays;
      const manualDays = manual.combined.totalDays;
      const reductionPct = manualDays > 0 ? Math.round((1 - aiDays / manualDays) * 1000) / 10 : 0;
      const aiCost = aiDays * rate;
      const manualCost = manualDays * rate;

      const phaseRows = ["sit", "e2e", "uat"].map((p) => {
        const r = withAI[p];
        if (!r) return "";
        const label = p.toUpperCase();
        return `<div class="calc-band-row" style="grid-template-columns:1fr auto;">
          <div class="calc-band-name">${label} ${tier("computed", "Computed")}</div>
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
          <div class="calc-result-sub">Estimated Testing Cost: <strong>${money(aiCost)}</strong> at ${money(rate)}/day</div>
        </div>

        <div class="calc-result-card">
          <div class="calc-result-head">
            <span class="calc-result-label">Manual scripting (same scope, same formula)</span>
            ${tier("computed", "Computed")}
          </div>
          <div class="calc-result-value">${days(manualDays)} <span style="font-size:15px;font-weight:400;color:var(--text-2)">person-days</span></div>
          <div class="calc-result-sub">${money(manualCost)} at the same day rate</div>
        </div>

        <div class="calc-total-strip">
          <div>
            <div class="calc-total-label">Potential effort reduction</div>
            <div class="calc-total-value">${reductionPct}%</div>
          </div>
          <div>
            <div class="calc-total-label">Potential cost impact</div>
            <div class="calc-total-value">${money(manualCost - aiCost)}</div>
          </div>
        </div>

        <div class="calc-result-card" style="margin-top:14px;">
          <div class="calc-result-label" style="margin-bottom:10px;">Phase breakdown (AI-assisted)</div>
          ${phaseRows}
        </div>

        <p class="calc-disclaimer">
          This is a planning estimate, not a quote. "Potential effort reduction" is the
          real difference between two runs of the same formula (AI-assisted vs. manual
          scripting) &mdash; it is not the 96% script-authoring ratio applied to the
          whole engagement, since execution, review, test data and sign-off time do not
          shrink with AI assistance. Change any input above and every number recalculates.
        </p>
      `;
    }

    render();
  };

  document.addEventListener("DOMContentLoaded", window.initTestingCostCalculator);
})();
