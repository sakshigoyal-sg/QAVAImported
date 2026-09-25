/**
 * Tab switcher for the merged ROI Analysis page (Testing Cost Calculator /
 * Implementation & Testing ROI). Purely a display toggle -- both calculators
 * already initialize themselves independently (testing-cost-calculator.js's
 * and roi-calculator.js's own DOMContentLoaded listeners), so switching tabs
 * never re-runs a calculation, it only shows/hides the panel that already
 * has a live result.
 */
(function () {
  document.addEventListener("DOMContentLoaded", function () {
    const tabs = Array.from(document.querySelectorAll(".roi-tab"));
    const panels = Array.from(document.querySelectorAll(".roi-tab-panel"));
    if (!tabs.length || !panels.length) return;

    function show(name) {
      tabs.forEach((t) => t.classList.toggle("current", t.dataset.roiTab === name));
      panels.forEach((p) => { p.hidden = p.dataset.roiPanel !== name; });
    }

    tabs.forEach((t) => t.addEventListener("click", () => show(t.dataset.roiTab)));
  });
})();
