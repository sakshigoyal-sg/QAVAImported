/* ============================================================================
   Packet UX-1 checkpoint — synthetic prototype data. REVISION 2 (post 8-role
   review). Every id/name is fictional and prefixed to make that unmistakable.
   Must never be copied into knowledge_base/, portal.db, or presented as
   genuine customer evidence — see prototypes/ux1-checkpoint/README.md.
   Field shapes mirror real API responses documented in DESIGN-NOTES.md's
   component classification table so the prototype reads as something the
   real backend could plausibly produce, not an invented shape. Coverage
   fields always carry an explicit status so "not assessed" (denominator
   unknown / never evaluated) is never confused with "gap" (assessed, found
   uncovered) — see DESIGN-NOTES.md.
   ============================================================================ */
window.UX1_MOCK = {

  projects: [
    { id: 'PROTO-P1', name: 'Northwind Distribution (Prototype)', client: 'Northwind GBU' },
    { id: 'PROTO-P2', name: 'Meridian Health System (Prototype)', client: 'Meridian Health' },
  ],
  activeProjectId: 'PROTO-P1',

  releases: ['26B', '26C', '26D'],
  activeRelease: '26D',

  environment: {
    name: 'FUSION_UAT', is_active: true, approved: true,
    approval_owner: 'M. Chen', expires_in_days: 12,
    allowed_adapter: 'playwright_fusion_v1', capability_level: 'L3',
  },

  user: { name: 'Marcus Chen', role: 'Project Admin', initials: 'MC' },

  notifications: {
    count: 5,
    items: [
      { title: '3 release blockers need owner review', kind: 'critical' },
      { title: 'Regression suite preview is stale — refresh before approving', kind: 'warn' },
      { title: 'Environment approval expires in 12 days', kind: 'warn' },
      { title: 'FDD draft ready for Procurement scope', kind: 'info' },
      { title: '26C validation-after-fixes run completed', kind: 'good' },
    ],
  },

  /* journey stepper shown on every page — visible connection between stages */
  journey: [
    { id: 'release', label: 'Release Decision', href: '01-release-command-centre.html' },
    { id: 'coverage', label: 'Business Process Coverage', href: '02-process-coverage-explorer.html' },
    { id: 'automation', label: 'Automation Operations', href: '03-automation-operations.html' },
  ],

  /* ===================== Prototype 1 — Release Command Centre ===================== */
  releaseCommandCentre: {
    // Status replaces a fabricated composite score: not every contributing
    // factor below has a defined denominator + trustworthy backend source +
    // a stated effect on readiness, so a single precise number would overstate
    // precision the data doesn't have. See DESIGN-NOTES.md.
    status: { level: 'not_ready', label: 'Not ready for sign-off' },
    headline: 'Release 26D is not ready for sign-off',
    reasons: '3 unresolved blockers · 2 findings pending owner review · regression suite not yet approved',
    targetDate: '2026-10-14',
    primaryAction: { label: 'Resolve release blockers', anchor: 'rc-queue' },

    // "Why this status" drilldown — directional signals, not a computed score.
    factors: [
      { label: 'Findings evidence-classified', value: '23 of 26', pct: 88, denominatorKnown: true, trustworthySource: true, effect: 'Higher = fewer findings still awaiting an evidence decision.' },
      { label: 'Regression candidates resolved to an active test', value: '23 of 42', pct: 54, denominatorKnown: true, trustworthySource: true, effect: 'Higher = fewer predicted regressions without an executable test yet.' },
      { label: 'Config cross-check complete', value: 'partially reviewed', pct: 71, denominatorKnown: false, trustworthySource: false, effect: 'Directional only — this project has not confirmed every config item against the release notes.' },
      { label: 'Environment approved for execution', value: 'FUSION_UAT approved', pct: 100, denominatorKnown: true, trustworthySource: true, effect: 'Must be 100% or no execution counts as verified evidence.' },
      { label: 'Blockers outstanding', value: '3 open', pct: 25, denominatorKnown: true, trustworthySource: true, effect: 'Lower = fewer critical items blocking sign-off.', inverse: true },
    ],

    changeSummary: [
      { label: 'Mandatory', value: 5, tone: 'danger' },
      { label: 'Opt-In', value: 11, tone: 'info' },
      { label: 'AI-Related', value: 4, tone: 'predicted' },
      { label: 'Informational', value: 19, tone: 'neutral' },
    ],

    // Funnel stages are explicit about denominators. Some transitions are
    // containment (a subset of the same base), others are fan-out (one input
    // can produce several outputs) — the two are drawn differently so the
    // page never implies every stage shares one denominator.
    funnel: [
      { id: 'impacted', label: 'Impacted findings', n: 26 },
      { id: 'classified', label: 'Evidence classified', n: 23, relation: 'subset', ratioLabel: '23 of 26', note: 'Same findings, evidence-reviewed' },
      { id: 'candidates', label: 'Regression candidates', n: 42, relation: 'fanout', ratioLabel: '42 from 23 findings', note: 'One finding can predict several regression tests — not a 1:1 narrowing' },
      { id: 'automated', label: 'Automated', n: 30, relation: 'subset', ratioLabel: '30 of 42', note: 'Candidates with an active automated definition' },
      { id: 'executed', label: 'Executed', n: 24, relation: 'subset', ratioLabel: '24 of 30', note: 'Automated tests that have run at least once' },
      { id: 'verified', label: 'Verified evidence', n: 17, relation: 'subset', ratioLabel: '17 of 24', note: 'Environment-approved, hash-verified evidence', gap: true },
    ],

    processImpactMap: [
      { pillar: 'Financials', modules: 5, risk: 'high' },
      { pillar: 'Procurement', modules: 4, risk: 'medium' },
      { pillar: 'HCM', modules: 3, risk: 'medium' },
      { pillar: 'Supply Chain', modules: 2, risk: 'low' },
    ],

    attentionQueue: [
      {
        id: 'PROTO-F-014', rank: 1, title: 'AP Invoice Approval Routing — mandatory workflow change',
        severity: 'critical', module: 'Payables',
        evidence: {
          resolution_status: 'RESOLVED_MODULE', match_strength: 'MODULE_SCOPE_MATCH',
          applicability_status: 'REVIEW_REQUIRED', integration_status: 'REQUIRED_NOT_CONFIRMED',
          decision_reason: 'Matched to project-scoped module "Accounts Payable" via governed module registry; requires human review because no confirmed configuration evidence exists yet for this change.',
          decision_evidence: [
            { label: 'Oracle Release Readiness Doc — 26D Financials', tier: 'VERIFIED' },
            { label: 'Project module registry match: Accounts Payable', tier: 'SUPPORTED' },
          ],
          linked_regression_tests: 6,
        },
        nextAction: 'Resolve release blocker',
        linkTo: { coverage: 'proc-invoice', automation: 'PROTO-S-1' },
      },
      {
        id: 'PROTO-F-021', rank: 2, title: 'Supplier Portal SSO — deprecated auth method removed',
        severity: 'critical', module: 'Procurement',
        evidence: {
          resolution_status: 'RESOLVED_MODULE', match_strength: 'MODULE_SCOPE_MATCH',
          applicability_status: 'POTENTIAL', integration_status: 'NOT_REQUIRED',
          decision_reason: 'Deprecated-auth pattern detected in release notes; module-scope match only — pillar-level confirmation not yet available.',
          decision_evidence: [
            { label: 'Oracle Release Readiness Doc — 26D Procurement', tier: 'VERIFIED' },
          ],
          linked_regression_tests: 3,
        },
        nextAction: 'Review affected processes',
        linkTo: { coverage: 'proc-supplier', automation: 'PROTO-S-2' },
      },
      {
        id: 'PROTO-F-030', rank: 3, title: 'Redwood UI — Expense Report submission page redesign',
        severity: 'high', module: 'Expenses',
        evidence: {
          resolution_status: 'RESOLVED_PILLAR', match_strength: 'PILLAR_SCOPE_MATCH',
          applicability_status: 'REVIEW_REQUIRED', integration_status: 'NOT_REQUIRED',
          decision_reason: 'Pillar-scope match on Financials; module-level resolution pending.',
          decision_evidence: [
            { label: 'Oracle Release Readiness Doc — 26D Redwood Changes', tier: 'VERIFIED' },
          ],
          linked_regression_tests: 8,
        },
        nextAction: 'Review affected processes',
        linkTo: null,
      },
      {
        id: 'PROTO-F-041', rank: 4, title: 'AI Agent: Invoice Matching Assistant — new opt-in capability',
        severity: 'medium', module: 'Payables',
        evidence: {
          resolution_status: 'RESOLVED_MODULE', match_strength: 'MODULE_SCOPE_MATCH',
          applicability_status: 'REVIEW_REQUIRED', integration_status: 'NOT_REQUIRED',
          decision_reason: 'AI capability detected against known-agent catalog for this release; opt-in, no forced regression.',
          decision_evidence: [
            { label: 'Oracle 26D AI Capability Catalog', tier: 'SUPPORTED' },
          ],
          linked_regression_tests: 0,
        },
        nextAction: 'Review opt-in decision',
        linkTo: null,
      },
      {
        id: 'PROTO-F-052', rank: 5, title: 'Regression suite preview is stale for this job',
        severity: 'medium', module: 'Cross-Module',
        evidence: null,
        nextAction: 'Refresh regression suite preview',
        linkTo: null,
      },
    ],

    // Kept but demoted to a drilldown, not a persistent card.
    signOff: { targetDate: '2026-10-14', progressPct: 61, stage: 'Analysis complete — awaiting blocker resolution' },
  },

  /* ===================== Prototype 2 — Business Process Coverage ===================== */
  processCoverage: {
    denominatorNote: 'Governed scenario coverage below comes from the OTM Scenario Library’s fixed, project-filtered catalog (real per project). Process-level automation/execution status comes from live per-project Knowledge Graph data. "Not assessed" means no governed scenario has been evaluated for that step yet — it is not the same as "0% covered."',

    // One realistic cross-module flow: Procurement → Supply Chain → Financials.
    flow: {
      id: 'flow-p2p', name: 'Procure-to-Pay', description: 'Requisition through payment — crosses Procurement, Supply Chain, and Financials.',
      highestRiskNodeId: 'node-invoice-match',
      nodes: [
        {
          id: 'node-requisition', name: 'Requisition Creation', module: 'Requisitioning', pillar: 'Procurement', order: 1,
          severity: 'none', coverage: { status: 'covered', covered: 6, denominator: 6 },
          automation: 'ready', execution: 'REAL_EXECUTION_EVIDENCE',
        },
        {
          id: 'node-po-approval', name: 'PO Approval', module: 'Requisitioning', pillar: 'Procurement', order: 2,
          severity: 'medium', coverage: { status: 'partial', covered: 4, denominator: 6 },
          automation: 'ready', execution: 'REAL_EXECUTION_ATTEMPT',
        },
        {
          id: 'node-goods-receipt', name: 'Goods Receipt', module: 'Inventory', pillar: 'Supply Chain', order: 3,
          severity: 'low', coverage: { status: 'not_assessed', covered: 0, denominator: null },
          automation: 'not-ready', execution: 'NOT_YET_RUN',
        },
        {
          id: 'node-invoice-match', name: 'Invoice Approval & Matching', module: 'Accounts Payable', pillar: 'Financials', order: 4,
          severity: 'critical', coverage: { status: 'partial', covered: 1, denominator: 3, gapCount: 1, notAssessedCount: 1 },
          automation: 'ready', execution: 'REAL_EXECUTION_ATTEMPT',
          linkedFindingId: 'PROTO-F-014',
        },
        {
          id: 'node-payment', name: 'Payment Processing', module: 'Payables', pillar: 'Financials', order: 5,
          severity: 'low', coverage: { status: 'covered', covered: 2, denominator: 2 },
          automation: 'ready', execution: 'REAL_EXECUTION_EVIDENCE',
        },
      ],
      edges: [
        { from: 'node-requisition', to: 'node-po-approval', crossModule: false },
        { from: 'node-po-approval', to: 'node-goods-receipt', crossModule: true },
        { from: 'node-goods-receipt', to: 'node-invoice-match', crossModule: true },
        { from: 'node-invoice-match', to: 'node-payment', crossModule: false },
      ],
    },

    // Inspector detail keyed by node id — the fields required by the review:
    // release impacts, covered/missing scenarios, automated/manual tests,
    // latest execution evidence, source & maturity, recommended next action.
    nodeDetail: {
      'node-requisition': {
        releaseImpacts: [],
        scenarios: { covered: ['Standard requisition creation', 'Requisition from catalog', 'Requisition approval routing', 'Requisition rejection', 'Requisition change order', 'Bulk requisition import'], gap: [], notAssessed: [] },
        tests: { automated: 6, manual: 0 },
        latestExecution: 'REAL_EXECUTION_EVIDENCE',
        source: 'SME-reviewed', maturity: 'Production-validated',
        recommendedAction: 'No action — fully covered and passing.',
      },
      'node-po-approval': {
        releaseImpacts: [],
        scenarios: { covered: ['Standard PO approval', 'Delegated approver routing', 'Multi-level approval threshold', 'Approval rejection'], gap: ['Emergency PO bypass approval'], notAssessed: ['Approval routing after org restructure'] },
        tests: { automated: 4, manual: 2 },
        latestExecution: 'REAL_EXECUTION_ATTEMPT',
        source: 'SME-reviewed', maturity: 'Production-validated',
        recommendedAction: 'Confirm whether "Emergency PO bypass approval" is in scope for 26D before sign-off.',
      },
      'node-goods-receipt': {
        releaseImpacts: [],
        scenarios: { covered: [], gap: [], notAssessed: ['Standard goods receipt', 'Partial receipt', 'Receipt against blanket PO'] },
        tests: { automated: 0, manual: 0 },
        latestExecution: 'NOT_YET_RUN',
        source: 'Not yet reviewed', maturity: 'Design-stage',
        recommendedAction: 'Schedule a governed-scenario review for Goods Receipt — no assessment exists yet, so coverage is unknown, not zero.',
      },
      'node-invoice-match': {
        releaseImpacts: [{ id: 'PROTO-F-014', title: 'AP Invoice Approval Routing — mandatory workflow change', severity: 'critical' }],
        scenarios: { covered: ['Invoice Approval Routing'], gap: ['Invoice Hold Resolution'], notAssessed: ['Duplicate Invoice Detection'] },
        tests: { automated: 5, manual: 1 },
        latestExecution: 'REAL_EXECUTION_ATTEMPT',
        source: 'Oracle Release Readiness Doc — 26D Financials (VERIFIED)', maturity: 'SME-reviewed, pending config confirmation',
        recommendedAction: 'Resolve the release blocker for Invoice Approval Routing, then confirm Invoice Hold Resolution is in scope.',
      },
      'node-payment': {
        releaseImpacts: [],
        scenarios: { covered: ['Electronic Funds Transfer Batch', 'Payment reconciliation'], gap: [], notAssessed: [] },
        tests: { automated: 2, manual: 0 },
        latestExecution: 'REAL_EXECUTION_EVIDENCE',
        source: 'SME-reviewed', maturity: 'Production-validated',
        recommendedAction: 'No action — fully covered and passing.',
      },
    },

    heatmap: {
      columns: ['Scenario coverage', 'Automation readiness', 'Execution health'],
      rows: [
        { id: 'node-requisition', process: 'Requisition Creation', pillar: 'Procurement', cells: [
          { status: 'covered', label: '6 of 6' }, { status: 'covered', label: 'Ready' }, { status: 'covered', label: 'Verified' } ] },
        { id: 'node-po-approval', process: 'PO Approval', pillar: 'Procurement', cells: [
          { status: 'partial', label: '4 of 6' }, { status: 'covered', label: 'Ready' }, { status: 'partial', label: 'Attempted' } ] },
        { id: 'node-goods-receipt', process: 'Goods Receipt', pillar: 'Supply Chain', cells: [
          { status: 'not_assessed', label: 'Not assessed' }, { status: 'gap', label: 'Not ready' }, { status: 'not_assessed', label: 'Not run' } ] },
        { id: 'node-invoice-match', process: 'Invoice Approval & Matching', pillar: 'Financials', cells: [
          { status: 'partial', label: '1 of 3' }, { status: 'covered', label: 'Ready' }, { status: 'partial', label: 'Attempted' } ] },
        { id: 'node-payment', process: 'Payment Processing', pillar: 'Financials', cells: [
          { status: 'covered', label: '2 of 2' }, { status: 'covered', label: 'Ready' }, { status: 'covered', label: 'Verified' } ] },
        { id: 'proc-supplier', process: 'Supplier SSO Authentication', pillar: 'Procurement', cells: [
          { status: 'gap', label: '0 of 2' }, { status: 'gap', label: 'Not ready' }, { status: 'not_assessed', label: 'Not run' } ] },
        { id: 'proc-onboard', process: 'New Hire Onboarding', pillar: 'HCM', cells: [
          { status: 'partial', label: '1 of 2' }, { status: 'covered', label: 'Ready' }, { status: 'partial', label: 'Mixed' } ] },
        { id: 'proc-close', process: 'Year-End Close Cycle', pillar: 'Financials', cells: [
          { status: 'covered', label: '1 of 1' }, { status: 'covered', label: 'Ready' }, { status: 'covered', label: 'Verified' } ] },
      ],
    },

    attentionGaps: [
      { label: 'Invoice Hold Resolution — assessed, not covered', nodeId: 'node-invoice-match' },
      { label: 'Goods Receipt — no scenario assessment exists yet', nodeId: 'node-goods-receipt' },
      { label: 'Supplier SSO Authentication — 0 of 2 governed scenarios covered', nodeId: 'proc-supplier' },
    ],

    // Kept for the "Hierarchy / Table" administrative mode — same underlying
    // node shape, deeper drill-down to individual tests.
    hierarchyTree: [
      {
        id: 'pillar-fin', name: 'Financials', type: 'pillar', coverage_pct: 82, bucket: 'strong',
        children: [
          {
            id: 'mod-ap', name: 'Accounts Payable', type: 'module', coverage_pct: 74, bucket: 'partial',
            children: [
              {
                id: 'proc-invoice', name: 'Invoice Approval & Matching', type: 'process', coverage_pct: 68, bucket: 'partial',
                children: [
                  {
                    id: 'scn-approval', name: 'Invoice Approval Routing', type: 'scenario', coverage_pct: 60, bucket: 'partial',
                    children: [
                      { id: 'tc-401', name: 'TC-401: 3-way match approval, standard PO', type: 'test', automation: 'ready', execution: 'REAL_EXECUTION_EVIDENCE' },
                      { id: 'tc-402', name: 'TC-402: Approval routing — delegated approver', type: 'test', automation: 'ready', execution: 'REAL_EXECUTION_ATTEMPT' },
                      { id: 'tc-403', name: 'TC-403: Approval rejection and resubmission', type: 'test', automation: 'not-ready', execution: 'NOT_YET_RUN' },
                    ],
                  },
                  {
                    id: 'scn-hold', name: 'Invoice Hold Resolution', type: 'scenario', coverage_pct: 50, bucket: 'gap',
                    children: [
                      { id: 'tc-410', name: 'TC-410: Price variance hold release', type: 'test', automation: 'mapping-incomplete', execution: 'NOT_YET_RUN' },
                    ],
                  },
                ],
              },
              {
                id: 'proc-payment', name: 'Payment Processing', type: 'process', coverage_pct: 90, bucket: 'strong',
                children: [
                  {
                    id: 'scn-eft', name: 'Electronic Funds Transfer Batch', type: 'scenario', coverage_pct: 95, bucket: 'strong',
                    children: [
                      { id: 'tc-420', name: 'TC-420: EFT batch generation and dispatch', type: 'test', automation: 'ready', execution: 'REAL_EXECUTION_EVIDENCE' },
                      { id: 'tc-421', name: 'TC-421: EFT batch reconciliation', type: 'test', automation: 'ready', execution: 'REAL_EXECUTION_EVIDENCE' },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
      {
        id: 'pillar-proc', name: 'Procurement', type: 'pillar', coverage_pct: 57, bucket: 'partial',
        children: [
          {
            id: 'mod-req', name: 'Requisitioning', type: 'module', coverage_pct: 57, bucket: 'partial',
            children: [
              {
                id: 'proc-supplier', name: 'Supplier Portal Access', type: 'process', coverage_pct: 40, bucket: 'gap',
                children: [
                  {
                    id: 'scn-sso', name: 'Supplier SSO Authentication', type: 'scenario', coverage_pct: 0, bucket: 'gap',
                    children: [
                      { id: 'tc-440', name: 'TC-440: Supplier SSO login — new auth method', type: 'test', automation: 'not-ready', execution: 'NOT_YET_RUN' },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
      {
        id: 'pillar-hcm', name: 'HCM', type: 'pillar', coverage_pct: 71, bucket: 'partial',
        children: [
          {
            id: 'mod-core-hr', name: 'Core HR', type: 'module', coverage_pct: 71, bucket: 'partial',
            children: [
              {
                id: 'proc-hire', name: 'Hire to Retire', type: 'process', coverage_pct: 71, bucket: 'partial',
                children: [
                  {
                    id: 'scn-onboard', name: 'New Hire Onboarding', type: 'scenario', coverage_pct: 71, bucket: 'partial',
                    children: [
                      { id: 'tc-450', name: 'TC-450: New hire record creation', type: 'test', automation: 'ready', execution: 'REAL_EXECUTION_EVIDENCE' },
                      { id: 'tc-451', name: 'TC-451: Benefits enrollment trigger', type: 'test', automation: 'ready', execution: 'MOCK_SIMULATION' },
                    ],
                  },
                ],
              },
            ],
          },
        ],
      },
    ],
  },

  /* ===================== Prototype 3 — Automation Operations ===================== */
  automation: {
    regressionProgress: { done: 471, total: 577, pct: 82 },

    activeRun: {
      id: 'PROTO-RUN-9931', suite: 'Full Automated Regression Pack', suiteId: 'PROTO-S-4b',
      status: 'running', progress: 62, elapsedLabel: '18m 42s elapsed', currentStage: 'Step 12 of 18 — Invoice hold validation',
    },

    environmentBlockers: [
      { title: 'FUSION_SANDBOX not approved', detail: 'Blocks 12 tests in "Year-End Close Regression Pack" from ever becoming verified evidence, regardless of pass/fail.', severity: 'warn' },
      { title: 'FUSION_UAT approval expires in 12 days', detail: 'Plan re-approval before the 26D sign-off date (2026-10-14) or verified-evidence runs will stop being possible.', severity: 'warn' },
    ],

    recommendedActivity: [
      { title: 'Run Supplier SSO Regression', detail: 'Blocked until 4 mapping gaps are resolved — resolving them is the highest-leverage action for 26D readiness.' },
      { title: 'Schedule Year-End Close validation', detail: 'Last verified run was on FUSION_SANDBOX (not environment-approved) — re-run on FUSION_UAT for real evidence.' },
    ],

    // Contextual single primary action for the page — computed to be the
    // single highest-leverage item, not "run everything."
    primaryAction: { label: 'Triage 4 failing or blocked tests', targetSuite: 'PROTO-S-1' },

    failuresNeedingTriage: 4,
    failureTriage: [
      {
        cause: 'Locator / mapping issue', count: 2, tone: 'warn',
        items: [
          { test: 'TC-403: Approval rejection and resubmission', suite: 'AP Invoice Approval Regression', suiteId: 'PROTO-S-1', detail: 'object_ref missing for "Reject" button' },
          { test: 'TC-440: Supplier SSO login — new auth method', suite: 'Supplier SSO Regression', suiteId: 'PROTO-S-2', detail: 'No locator recorded — flow never mapped' },
        ],
      },
      {
        cause: 'Real execution failure', count: 1, tone: 'danger',
        items: [
          { test: 'TC-410: Price variance hold release', suite: 'AP Invoice Approval Regression', suiteId: 'PROTO-S-1', detail: 'Assertion mismatch on hold-status field' },
        ],
      },
      {
        cause: 'Environment / adapter mismatch', count: 1, tone: 'neutral',
        items: [
          { test: 'TC-421: EFT batch reconciliation', suite: 'Year-End Close Regression Pack', suiteId: 'PROTO-S-4', detail: 'Ran on FUSION_SANDBOX — not an approved environment, so this cannot count as verified evidence even though it passed' },
        ],
      },
    ],

    suiteGroups: [
      {
        release: '26D', process: 'Financials — Accounts Payable',
        suites: [
          {
            id: 'PROTO-S-1', name: 'AP Invoice Approval Regression', tests: 18, passed: 14, failed: 2, blocked: 2,
            mappingGaps: [{ test: 'TC-403', issue: 'Locator not resolved for "Reject" button' }],
            environment: 'FUSION_UAT',
            evidence: { verified: 11, attempt: 3, mock: 0, none: 2 },
            state: 'ready-to-execute', approvalState: 'Not yet approved for release',
            nextAction: 'Triage 2 failing tests, then re-run',
            runHistory: [
              { id: 'r1', date: '2026-09-01', passRate: 78, durationMin: 22, status: 'completed' },
              { id: 'r2', date: '2026-08-25', passRate: 72, durationMin: 24, status: 'completed' },
              { id: 'r3', date: '2026-08-18', passRate: 65, durationMin: 26, status: 'completed' },
            ],
          },
          {
            id: 'PROTO-S-2', name: 'Supplier SSO Regression', tests: 6, passed: 0, failed: 0, blocked: 6,
            mappingGaps: [
              { test: 'TC-440', issue: 'No locator recorded — flow never mapped' },
              { test: 'TC-441', issue: 'Object ref missing for SSO redirect step' },
              { test: 'TC-442', issue: 'Object ref missing for consent screen' },
              { test: 'TC-443', issue: 'No locator recorded for error state' },
            ],
            environment: '—',
            evidence: { verified: 0, attempt: 0, mock: 0, none: 6 },
            state: 'mapping-incomplete', approvalState: 'Cannot be approved — no runnable tests',
            nextAction: 'Resolve 4 mapping gaps before this suite can run',
            runHistory: [],
          },
        ],
      },
      {
        release: '26C', process: 'HCM — Core Process Pack',
        suites: [
          {
            id: 'PROTO-S-3', name: 'HCM Core Process Pack', tests: 28, passed: 28, failed: 0, blocked: 0,
            mappingGaps: [],
            environment: 'FUSION_UAT',
            evidence: { verified: 24, attempt: 4, mock: 0, none: 0 },
            state: 'verified-approved', approvalState: 'Approved for release 26C',
            nextAction: 'No action — verified and approved',
            runHistory: [
              { id: 'r1', date: '2026-08-28', passRate: 100, durationMin: 31, status: 'completed' },
              { id: 'r2', date: '2026-08-14', passRate: 96, durationMin: 33, status: 'completed' },
            ],
          },
          {
            id: 'PROTO-S-4', name: 'Year-End Close Regression Pack', tests: 12, passed: 12, failed: 0, blocked: 0,
            mappingGaps: [],
            environment: 'FUSION_SANDBOX',
            evidence: { verified: 0, attempt: 12, mock: 0, none: 0 },
            state: 'real-attempted', approvalState: 'Cannot be approved — environment not approved',
            nextAction: 'Re-run on FUSION_UAT to produce verified evidence',
            runHistory: [
              { id: 'r1', date: '2026-08-30', passRate: 100, durationMin: 19, status: 'completed' },
            ],
          },
          {
            id: 'PROTO-S-4b', name: 'Full Automated Regression Pack', tests: 511, passed: 471, failed: 0, blocked: 0,
            mappingGaps: [],
            environment: 'FUSION_UAT',
            evidence: { verified: 471, attempt: 0, mock: 0, none: 40 },
            state: 'ready-to-execute', approvalState: 'Not yet approved for release',
            nextAction: 'Run in progress — see Active Run above',
            runHistory: [
              { id: 'r1', date: '2026-09-01', passRate: 100, durationMin: 47, status: 'completed' },
              { id: 'r2', date: '2026-08-25', passRate: 98, durationMin: 49, status: 'completed' },
              { id: 'r3', date: '2026-08-18', passRate: 94, durationMin: 52, status: 'completed' },
              { id: 'r4', date: '2026-08-11', passRate: 91, durationMin: 55, status: 'completed' },
            ],
          },
        ],
      },
      {
        release: '26D', process: 'Designed, not yet executable',
        suites: [
          {
            id: 'PROTO-S-5', name: 'AI Agent Invoice Matching — Draft Flow', tests: 5, passed: 0, failed: 0, blocked: 0,
            mappingGaps: [],
            environment: '—',
            evidence: { verified: 0, attempt: 0, mock: 0, none: 5 },
            state: 'designed-not-executable', approvalState: 'Not applicable — not yet executable',
            nextAction: 'Complete flow authoring and object mapping',
            runHistory: [],
          },
        ],
      },
    ],
  },
};
