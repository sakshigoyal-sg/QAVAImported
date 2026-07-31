// ═══════════════════════════════════════════════════════════════════════════
// AutomationDataProvider — mock data source for the Test Automation &
// Regression Assurance page (2026-07-30).
//
// This is a frontend/demo-only feature: no automation execution engine exists
// in this codebase yet, and no backend endpoints back this page. Every method
// below returns plain, UI-shaped JS data synchronously (or via a short
// setTimeout for the simulated run). Nothing here assumes a specific future
// execution engine (Playwright/Selenium/Worksoft/Oracle-native/etc.) or a
// specific REST contract — swapping a method's body for a real `_apiFetch`
// call later requires no change at any call site in portal.js.
//
// All numbers are placeholder values pending live automation-engine
// integration.
// ═══════════════════════════════════════════════════════════════════════════

const AutomationDataProvider = (() => {

  // Release framing: 26B has been GA since May 2026 and is the stable
  // baseline. 26C is the upcoming release (GA August 2026) — this service
  // model is "once a release lands on our Test instance, we validate it
  // there ahead of GA," so 26C is what's actively being tested, not yet in
  // Production.
  const DASHBOARD_SUMMARY = {
    project: 'Global Manufacturing Transformation',
    environment: 'Test',
    current_release: 'Oracle Fusion 26C (Test — pre-GA)',
    last_execution: 'July 28, 2026',
    health: 'Regression Ready',
  };

  // automated_tests intentionally matches the latest run's tests_executed
  // (RECENT_RUNS[0].tests / REGRESSION_SUMMARY.release_26c.tests_executed) —
  // the tests a run executes are, by definition, the automated ones.
  // total_tests is the full repository (automated + ready + manual).
  const KPIS = {
    total_tests: 1560,
    automated_tests: 1248,
    automation_ready: 198,
    manual_tests: 114,
    automation_coverage_pct: 80,
    last_pass_rate_pct: 95.2,
  };
  const REPOSITORY_TOTAL = KPIS.total_tests;

  // Per-module repository size — sums to REPOSITORY_TOTAL exactly, so a
  // module-filtered Test Repository view can state a real module total
  // instead of leaving a filtered count of 2-3 sample rows unexplained
  // against the page-level 1,560 figure.
  const MODULE_ASSET_TOTALS = {
    'Financials':        320,
    'Procurement':       260,
    'Supply Chain':      300,
    'Manufacturing':     240,
    'Order Management':  260,
    'HCM':               180,
  };

  // Suites the "Run Regression Automation" trigger can be scoped to. 'all'
  // runs the full KPIS.automated_tests count; module-scoped suites run that
  // module's automated share (COVERAGE_BY_MODULE.automated_pct of its
  // MODULE_ASSET_TOTALS entry); 'integrations' is type-scoped, not
  // module-scoped, and pulls from TEST_REPOSITORY's Integration-type count.
  const SUITE_OPTIONS = [
    { value: 'all',           label: 'Full Regression Suite' },
    { value: 'Financials',        label: 'Financials Only' },
    { value: 'Procurement',       label: 'Procurement Only' },
    { value: 'Supply Chain',      label: 'Supply Chain (SCM) Only' },
    { value: 'Manufacturing',     label: 'Manufacturing Only' },
    { value: 'Order Management',  label: 'Order Management Only' },
    { value: 'HCM',                label: 'HCM Only' },
    { value: 'integrations',      label: 'Integrations Only' },
  ];

  // Kept in sync with KPIS.automation_coverage_pct (their average must equal
  // it) and floored at 70% per module — no pillar shows below that, and the
  // simple average of these six values is exactly 80.
  const COVERAGE_BY_MODULE = [
    { module: 'Financials',        automated_pct: 88 },
    { module: 'Procurement',       automated_pct: 84 },
    { module: 'Supply Chain',      automated_pct: 78 },
    { module: 'Manufacturing',     automated_pct: 72 },
    { module: 'Order Management',  automated_pct: 82 },
    { module: 'HCM',               automated_pct: 76 },
  ];

  const TEST_REPOSITORY = [
    { test_id: 'TC-FIN-001', name: 'Validate Supplier Invoice Creation',        module: 'Financials',       process: 'Payables',            type: 'Functional',   status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Passed', release_coverage: '26B, 26C' },
    { test_id: 'TC-FIN-014', name: 'Post Journal Entry to General Ledger',      module: 'Financials',       process: 'General Ledger',      type: 'Regression',   status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Passed', release_coverage: '25D, 26B, 26C' },
    { test_id: 'TC-PO-014',  name: 'Create Purchase Order with Approval Workflow', module: 'Procurement',   process: 'Procure to Pay',      type: 'End-to-End',   status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Failed', release_coverage: '26B, 26C' },
    { test_id: 'TC-PO-022',  name: 'Approve Purchase Order',                    module: 'Procurement',      process: 'Procure to Pay',      type: 'Functional',   status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Failed', release_coverage: '26B, 26C' },
    { test_id: 'TC-INV-022', name: 'Perform Inventory Transfer',                module: 'Supply Chain',     process: 'Inventory Management', type: 'Functional',  status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Passed', release_coverage: '26B, 26C' },
    { test_id: 'TC-INV-031', name: 'Reconcile Cycle Count Variance',            module: 'Supply Chain',     process: 'Inventory Management', type: 'Reconciliation', status: 'Automation Ready',    last_execution: '—',            last_result: '—',      release_coverage: '26C' },
    { test_id: 'TC-MFG-031', name: 'Complete Manufacturing Work Order',         module: 'Manufacturing',    process: 'Discrete Manufacturing', type: 'End-to-End', status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Failed', release_coverage: '26B, 26C' },
    { test_id: 'TC-MFG-045', name: 'Perform Work Order Backflush',              module: 'Manufacturing',    process: 'Process Manufacturing', type: 'Functional',  status: 'Manual',                 last_execution: 'Jun 18, 2026', last_result: 'Passed', release_coverage: '26B' },
    { test_id: 'TC-OM-018',  name: 'Create Sales Order',                        module: 'Order Management', process: 'Order to Cash',       type: 'Functional',   status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Passed', release_coverage: '26B, 26C' },
    { test_id: 'TC-OM-027',  name: 'Ship Confirm Order',                        module: 'Order Management', process: 'Order to Cash',       type: 'Integration',  status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Failed', release_coverage: '26B, 26C' },
    { test_id: 'TC-OM-035',  name: 'Process Return Order',                      module: 'Order Management', process: 'Order to Cash',       type: 'Functional',   status: 'Automated',              last_execution: 'Jul 28, 2026', last_result: 'Passed', release_coverage: '26B, 26C' },
    { test_id: 'TC-OM-041',  name: 'Apply Order Hold and Release',              module: 'Order Management', process: 'Order to Cash',       type: 'Negative',     status: 'Automation Ready',       last_execution: '—',            last_result: '—',      release_coverage: '26C' },
    { test_id: 'TC-HCM-009', name: 'Process New Hire Onboarding',               module: 'HCM',              process: 'Hire to Retire',      type: 'End-to-End',   status: 'Under Development',      last_execution: '—',            last_result: '—',      release_coverage: '26C' },
    { test_id: 'TC-SEC-004', name: 'Validate Segregation of Duties Ruleset',    module: 'Financials',       process: 'Security & Roles',    type: 'Security',     status: 'Not Suitable for Automation', last_execution: 'Jun 02, 2026', last_result: 'Passed', release_coverage: '26B' },
  ];

  const RELEASE_COMPARISON = [
    { test_id: 'TC-PO-022',  scenario: 'Approve Purchase Order',              module: 'Procurement',      result_26b: 'Pass', result_26c: 'Fail', comparison: 'Potential Regression', impact: 'High' },
    { test_id: 'TC-OM-018',  scenario: 'Create Sales Order',                  module: 'Order Management', result_26b: 'Pass', result_26c: 'Pass', comparison: 'Stable',                impact: 'None' },
    { test_id: 'TC-OM-027',  scenario: 'Ship Confirm Order',                  module: 'Order Management', result_26b: 'Pass', result_26c: 'Fail', comparison: 'Potential Regression', impact: 'Medium' },
    { test_id: 'TC-MFG-031', scenario: 'Create / Complete Work Order',        module: 'Manufacturing',    result_26b: 'Pass', result_26c: 'Pass', comparison: 'Stable',                impact: 'None' },
    { test_id: 'TC-MFG-045', scenario: 'Perform Work Order Backflush',        module: 'Manufacturing',    result_26b: 'Pass', result_26c: 'Fail', comparison: 'Potential Regression', impact: 'High' },
    { test_id: 'TC-INV-022', scenario: 'Perform Inventory Transfer',          module: 'Supply Chain',     result_26b: 'Pass', result_26c: 'Pass', comparison: 'Stable',                impact: 'None' },
    { test_id: 'TC-FIN-001', scenario: 'Validate Supplier Invoice Creation',  module: 'Financials',       result_26b: 'Pass', result_26c: 'Pass', comparison: 'Stable',                impact: 'None' },
    { test_id: 'TC-PO-014',  scenario: 'Create Purchase Order with Approval Workflow', module: 'Procurement', result_26b: 'Fail', result_26c: 'Pass', comparison: 'Fixed',            impact: 'Low' },
    { test_id: 'TC-INV-031', scenario: 'Reconcile Cycle Count Variance',      module: 'Supply Chain',     result_26b: 'Not Executed', result_26c: 'Pass', comparison: 'Newly Covered', impact: 'None' },
  ];

  // release_26b matches RECENT_RUNS' 26B baseline run below (GA since May
  // 2026); release_26c matches the most recent (post-fix) 26C Test-instance
  // run — both by construction, not coincidence, so the KPI row and Run
  // History table never disagree. Blocked counts are kept low (<=12) across
  // every run — a well-run suite has few environment/data blockers, not
  // dozens of them.
  const REGRESSION_SUMMARY = {
    release_26b: { tests_executed: 1200, passed: 1176, failed: 14, blocked: 10, pass_rate_pct: 98.0 },
    release_26c: { tests_executed: 1248, passed: 1188, failed: 50, blocked: 10, pass_rate_pct: 95.2 },
    impact: {
      behavior_changed: 18,
      needs_script_update: 7,
      needs_new_test_data: 4,
      needs_navigation_update: 3,
      needs_functional_review: 4,
    },
  };

  const IMPACTED_TESTS = [
    { test_id: 'TC-PO-022',  name: 'Approve Purchase Order',        module: 'Procurement',      release: '26C', failure_type: 'Functional Regression',   severity: 'High',     status: 'Open', action: 'Review' },
    { test_id: 'TC-OM-027',  name: 'Ship Confirm Order',            module: 'Order Management', release: '26C', failure_type: 'Integration Failure',     severity: 'Medium',   status: 'Open', action: 'Retest' },
    { test_id: 'TC-MFG-045', name: 'Perform Work Order Backflush',  module: 'Manufacturing',    release: '26C', failure_type: 'UI / Redwood Change',      severity: 'High',     status: 'Open', action: 'Update Automation' },
    { test_id: 'TC-MFG-031', name: 'Complete Manufacturing Work Order', module: 'Manufacturing', release: '26C', failure_type: 'Navigation Change',       severity: 'Medium',   status: 'Open', action: 'Update Automation' },
    { test_id: 'TC-INV-031', name: 'Reconcile Cycle Count Variance', module: 'Supply Chain',    release: '26C', failure_type: 'Test Data Issue',          severity: 'Low',      status: 'Open', action: 'Update Test Data' },
    { test_id: 'TC-HCM-009', name: 'Process New Hire Onboarding',   module: 'HCM',               release: '26C', failure_type: 'Expected Product Change', severity: 'Low',      status: 'Closed', action: 'Close as Expected Change' },
  ];

  // Three-run narrative, oldest to newest: (1) a 26B baseline run — 26B has
  // been GA since May 2026, so this establishes how stable the suite is on
  // the current production release; (2) the first run against 26C on the
  // Test instance shortly after Oracle made it available there (26C GAs
  // August 2026; Test-instance access typically opens a few weeks ahead of
  // that), where the pass rate visibly dips as the new release introduces
  // regressions; (3) a follow-up Test-instance run after fixes, recovering
  // close to (but not exactly) the 26B baseline, ahead of 26C's GA. Array
  // order is most-recent-first to match how Run History renders it.
  const RECENT_RUNS = [
    {
      run_id: 'REG-26C-0728', release: '26C', environment: 'Test', scope: 'Full Regression Suite',
      tests: 1248, passed: 1188, failed: 50, blocked: 10,
      pass_rate_pct: 95.2, status: 'Completed', date: 'Jul 28, 2026',
      start_time: '2026-07-28 02:00 UTC', end_time: '2026-07-28 03:41 UTC',
      notes: 'Post-fix regression pass on the 26C Test instance, after remediating the navigation and workflow regressions surfaced by the July 8 run.',
    },
    {
      run_id: 'REG-26C-0708', release: '26C', environment: 'Test', scope: 'Full Regression Suite',
      tests: 1235, passed: 1113, failed: 110, blocked: 12,
      pass_rate_pct: 90.1, status: 'Completed', date: 'Jul 08, 2026',
      start_time: '2026-07-08 02:00 UTC', end_time: '2026-07-08 03:58 UTC',
      notes: 'First regression pass after 26C became available on our Test instance — surfaced navigation and workflow regressions in Manufacturing and Procurement ahead of the August GA.',
    },
    {
      run_id: 'REG-26B-0602', release: '26B', environment: 'Production', scope: 'Full Regression Suite',
      tests: 1200, passed: 1176, failed: 14, blocked: 10,
      pass_rate_pct: 98.0, status: 'Completed', date: 'Jun 02, 2026',
      start_time: '2026-06-02 02:00 UTC', end_time: '2026-06-02 03:17 UTC',
      notes: '26B production baseline regression pass (26B GA since May 2026), used to measure suite stability ahead of validating 26C.',
    },
  ];

  const RUN_STAGES = [
    'Loading Oracle Release Impact',
    'Identifying Impacted Modules',
    'Selecting Relevant Regression Tests',
    'Executing Regression Suite',
    'Comparing Results with Prior Release',
    'Identifying Potential Regressions',
  ];

  // Not module-scoped — pulled from TEST_REPOSITORY's Integration-type rows'
  // real-world scale, kept as its own figure since "Integrations Only" cuts
  // across every module rather than belonging to one.
  const INTEGRATIONS_TOTAL = 96;

  function getSuiteInfo(scopeValue) {
    if (scopeValue === 'all' || !scopeValue) {
      return { label: 'Full Regression Suite', testCount: KPIS.automated_tests };
    }
    if (scopeValue === 'integrations') {
      return { label: 'Integrations Only', testCount: INTEGRATIONS_TOTAL };
    }
    const moduleTotal = MODULE_ASSET_TOTALS[scopeValue];
    const moduleCoverage = COVERAGE_BY_MODULE.find(c => c.module === scopeValue);
    if (!moduleTotal || !moduleCoverage) return { label: 'Full Regression Suite', testCount: KPIS.automated_tests };
    return { label: `${scopeValue} Only`, testCount: Math.round(moduleTotal * moduleCoverage.automated_pct / 100) };
  }

  return {
    getDashboardSummary: () => ({ ...DASHBOARD_SUMMARY }),
    getKpis: () => ({ ...KPIS }),
    getTestRepository: () => TEST_REPOSITORY.map(t => ({ ...t })),
    getRepositoryTotal: () => REPOSITORY_TOTAL,
    getModuleAssetTotal: (module) => MODULE_ASSET_TOTALS[module] || null,
    getCoverageByModule: () => COVERAGE_BY_MODULE.map(c => ({ ...c })),
    getReleaseComparison: (_fromRelease, _toRelease) => RELEASE_COMPARISON.map(r => ({ ...r })),
    getRegressionSummary: () => JSON.parse(JSON.stringify(REGRESSION_SUMMARY)),
    getImpactedTests: () => IMPACTED_TESTS.map(t => ({ ...t })),
    getRecentRuns: () => RECENT_RUNS.map(r => ({ ...r })),
    getRunDetail: (runId) => RECENT_RUNS.find(r => r.run_id === runId) || null,
    getSuiteOptions: () => SUITE_OPTIONS.map(s => ({ ...s })),
    getSuiteInfo,

    // Kicks off a simulated multi-stage regression run scoped to `scopeValue`
    // (a SUITE_OPTIONS value). `onStage(label, index, total)` fires once per
    // stage for visual feedback; `onQueued(info)` fires once, right away,
    // with the suite's label/test count so the UI can say what's running;
    // `onSettled()` fires once after the last stage, so the UI can drop back
    // to a persistent "in progress" message instead of freezing on the last
    // stage's label forever. There is no completion callback — a real
    // regression run takes far longer than this page stays open, so the UI
    // is expected to leave the run showing "in progress" rather than
    // fabricate a finish. Nothing here executes real automation.
    runRegression(scopeValue, onStage, onQueued, onSettled) {
      const info = getSuiteInfo(scopeValue);
      if (onQueued) onQueued(info);
      RUN_STAGES.forEach((label, i) => {
        setTimeout(() => onStage(label, i, RUN_STAGES.length), (i + 1) * 700);
      });
      if (onSettled) setTimeout(onSettled, (RUN_STAGES.length + 1) * 700);
    },
  };
})();
