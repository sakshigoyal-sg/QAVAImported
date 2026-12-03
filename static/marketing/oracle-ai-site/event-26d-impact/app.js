/* Oracle AI World 2026 event booth page — "What does Oracle Fusion 26D mean
 * for your business?" Vanilla JS, no framework, no build step (matches the
 * rest of static/marketing/oracle-ai-site/'s hand-written scripts). Written in
 * plain ES5 syntax so it runs on the older phones visitors may bring.
 *
 * This file owns four things:
 *   1. The wizard UI: a welcome step, steps 1-6, and a single-change page. Each
 *      step is one render function; chips and form fields update IN PLACE (no
 *      re-render) so keyboard focus, scroll position and typed text survive.
 *   2. Fetching the public catalogue/relevance JSON (core/event_catalogue.py via
 *      /api/event/26d-impact/*) and filtering it client-side. Steps 1, 2 and 4
 *      never wait for it; steps 3 and 5-6 show a skeleton and a Retry button.
 *   3. The real lead-capture POST, with timeout, readable errors and retry.
 *      What the visitor picked and typed is kept in memory and in
 *      sessionStorage, so a failed POST, a reload or the phone's Back gesture
 *      never loses it.
 *   4. Browser history: every step change is a history entry, so the Back
 *      gesture steps back through the wizard instead of leaving the page.
 *
 * The INDUSTRIES/PILLARS/MODULES_BY_PILLAR constants below are the same
 * controlled vocabulary app.py validates server-side (kept in sync by hand —
 * see the comment above the Python copy in app.py's event-booth route block).
 */
(function () {
  "use strict";

  var CAT_URL = "/api/event/26d-impact/catalogue";
  var REL_URL = "/api/event/26d-impact/industry-relevance";
  var LEAD_URL = "/api/event/26d-impact/leads";
  var STORE_KEY = "evt26d.v2";
  var BASE_TITLE = document.title;

  var PAGE_GROUP = 8;        // cards shown per module group before "Show more"
  var PAGE_FLAT = 20;        // cards shown in a filtered list before "Show more"
  var MODBAR_TOP = 10;       // rows of the module chart shown before "Show all"
  var MODULE_FILTER_MIN = 12;  // a pillar with more modules than this gets a filter box

  var INDUSTRIES = ["Manufacturing", "Retail and Distribution", "Financial Services",
    "Healthcare", "Professional Services", "Technology", "Other"];

  var PILLARS = ["ERP", "SCM", "HCM", "CX", "EPM", "Platform, AI Agents and Redwood"];

  var VERIFIED_PILLARS = { "ERP": true, "SCM": true, "HCM": true, "Platform, AI Agents and Redwood": true };

  // Mirrors scripts/export_26d_event_catalogue.py's MODULE_MAP exactly — one
  // real Oracle product area per entry, ordered by real 26D frequency (most
  // common first). Kept in sync by hand (see the file header comment). A module
  // with no change in the loaded catalogue is not offered (see modulesWithRows).
  var MODULES_BY_PILLAR = {
    "ERP": ["Financials", "Procurement", "Risk Management (Redwood)", "Self Service Procurement",
      "Project Management", "Manufacturing", "Risk Management (Classic)", "Resource Management",
      "Maintenance", "Inventory Management", "E-Signatures and E-Records",
      "Planning, Scheduling, and Forecasting", "Pricing", "Asset Acquisition, Maintenance, and Lease",
      "Supply Chain Financial Orchestration", "AI Agent Studio", "Ledger Agent", "Other ERP changes"],
    "SCM": ["Inventory Management", "Procurement", "Demand Management", "Manufacturing",
      "Self Service Procurement", "Order Management", "Maintenance",
      "Common Technologies and User Experience", "Product Lifecycle Management", "Supply Planning",
      "WMS Common", "Outbound Logistics", "Financials", "Inventory Operations", "Inbound Logistics",
      "Redwood Mobile WMS", "Sales and Operations Planning", "Sourcing", "Cloud SCM Integration",
      "Resource Management", "Purchasing", "E-Signatures and E-Records",
      "Planning, Scheduling, and Forecasting", "Pricing", "Asset Acquisition, Maintenance, and Lease",
      "Supply Chain Financial Orchestration", "Smart Operations", "Discrete Manufacturing",
      "Quality Inspection Management", "Common Procurement", "AI Agent Studio", "Supplier Portal",
      "Other SCM changes"],
    "HCM": ["Human Resources", "Payroll", "Recruiting", "Compensation",
      "Common Technologies and User Experience", "Learning and Development", "Oracle Me Employee Experience",
      "Workforce Scheduling", "Time and Labor", "Help Desk", "Manufacturing", "Absence Management",
      "Benefits", "HCM Common", "Global Human Resources", "Opportunity Marketplace", "Dynamic Skills",
      "Resource Management", "Maintenance", "Employment", "Inventory Management",
      "E-Signatures and E-Records", "Planning, Scheduling, and Forecasting", "Pricing",
      "Asset Acquisition, Maintenance, and Lease", "Supply Chain Financial Orchestration",
      "Human Capital Management for Peru", "Payroll for India", "AI Agent Studio",
      "Learning Administrators", "Learners", "Learning Connect", "Global Payroll", "Workforce Modeling",
      "Workforce Directory Management", "HCM Data Loader", "HCM Extracts", "Other HCM changes"],
    "CX": ["Sales", "Service and Enterprise Contracts"],
    "EPM": ["Planning", "Financial Consolidation and Account Reconciliation"],
    "Platform, AI Agents and Redwood": ["Redwood UX", "AI Agent Studio", "Reporting and Analytics", "Applications Security"]
  };

  var STEP_LABELS = ["Industry", "Fusion pillars", "Modules", "Your details", "Your 26D impact view", "How InfoBeans can help"];

  var QAVA_URL = "https://infobeans.ai/qava-for-oracle/";

  // Reductions published on the marketing site (pages.py hub stats): 70% faster
  // release validation, 80% less testing effort. The closing-step figure is an
  // illustrative estimate built from these and the effort assumptions below.
  var QAVA_REVIEW_REDUCTION = 0.7;
  var QAVA_TEST_REDUCTION = 0.8;
  var EST_HOURS = { triage: 0.5, assess: 4, validate: 3, adopt: 2 };  // per change, illustrative

  var state = {
    step: 0,                // 0 = welcome, 1-5 = wizard, 6 = closing value page
    industries: new Set(),
    pillars: new Set(),
    // modulesByPillar: { "ERP": Set("Financials", ...), ... }
    modulesByPillar: {},
    catalogue: null,
    relevance: null,
    moduleCounts: {},       // pillar -> module -> number of changes (from the catalogue)
    dataStatus: "idle",     // idle | loading | ready | error
    dataError: "",
    dataSlow: false,
    dataPromise: null,
    lead: { work_email: "" },
    consent: false,
    fieldErrors: {},
    submitState: "idle",    // idle | submitting | error | success
    submitError: "",
    resultsFilter: null,    // { kind: "module"|"enablement"|"impact"|"severity", value, label }
    detailChangeId: null,   // set when a single change card is opened full-page
    lastOpenedId: null,     // the card a visitor opened, so Back can return focus to it
    shown: {},              // list key -> number of cards currently rendered
    modbarAll: false,
    printAll: false,
    sharedNote: ""
  };

  var memo = { sig: null, res: null, ins: null };
  var lists = {};           // list key -> full row array (for "Show more")
  var renderedStep = -1;
  var renderedDetail = null;
  var slowTimer = null;

  // ── InfoBeans priority (disclosed, rule-based — never shown as Oracle's own rating) ──
  // Computed only from fields Oracle itself publishes (impact scale, enablement
  // action, agentic flag, opt-in-closing flag). No invented data; the rule is
  // stated in the UI caption next to every place this appears.
  function prioritize(row) {
    if (row.opt_in_ends_26d || row.oracle_impact === "Larger scale" || row.is_agentic) return "High";
    if (row.opt_in_required || row.is_ai_related ||
        (row.oracle_enablement || "").indexOf("Setup") !== -1) return "Medium";
    return "Low";
  }

  // "Action may be needed" badge — only on genuinely certain Oracle signals.
  // A plain `indexOf("Setup")` substring match previously also caught
  // Oracle's own "Potential Setup" classification (Oracle's wording for "we
  // aren't sure yet"), which pushed this badge onto 68% of all 652 changes —
  // so close to "every card" that it stopped meaning anything. "Potential
  // Setup" alone no longer triggers it; "Setup Required" (definite) still
  // does, as do opt-in and Oracle's own workflow-review flag.
  function needsAction(row) {
    var oe = row.oracle_enablement || "";
    return !!(row.opt_in_required || row.needs_workflow_review ||
      oe.indexOf("Setup Required") !== -1 || oe === "Opt In plus Setup");
  }

  var SEVERITY_COLOR = { High: "var(--red)", Medium: "var(--amber)", Low: "var(--green)" };
  // Ordered to avoid leaning on red for charts that aren't severity-coded —
  // red is reserved for the InfoBeans-priority donut and the module bar chart.
  var DONUT_PALETTE = ["var(--charcoal)", "var(--purple)", "var(--amber)", "var(--green)",
    "var(--text-2)", "#0e7490", "#1d4ed8", "var(--red)"];

  var QAVA_MARK = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" ' +
    'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2l2.3 6.8L21 11l-6.7 2.2L12 20l-2.3-6.8L3 11l6.7-2.2z"/></svg>';
  var CHECK_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>';

  var app = document.getElementById("evt-app");
  var live = document.getElementById("evt-live");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // Only https links are ever put in an href, whatever the data says.
  function safeUrl(u) {
    try {
      var p = new URL(String(u || ""), window.location.href);
      return p.protocol === "https:" ? p.href : "";
    } catch (e) { return ""; }
  }

  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  function announce(text) {
    if (!live) return;
    live.textContent = "";
    window.setTimeout(function () { live.textContent = text; }, 40);
  }

  function attrSel(name, value) { return "[" + name + '="' + String(value).replace(/(["\\])/g, "\\$1") + '"]'; }

  function reducedMotion() {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  // The site stylesheet sets `html { scroll-behavior: smooth }`, which would animate a plain
  // scrollTo() across a long page. A step change or Back must land instantly, so smooth
  // scrolling is switched off for the one jump.
  function jumpTo(y) {
    var root = document.documentElement;
    var prev = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    // scrollTo() reads scroll-behavior from the style as last computed, so the override
    // must be flushed first or the browser still sees "smooth" and animates the jump.
    void window.getComputedStyle(root).scrollBehavior;
    window.scrollTo(0, y);
    root.style.scrollBehavior = prev;
  }

  function scrollToEl(el) {
    if (!el) return;
    if (el.scrollIntoView) el.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
  }

  // ── Session persistence (best effort: storage can be blocked or full) ──────
  function snapshot() {
    var mods = {};
    Object.keys(state.modulesByPillar).forEach(function (p) { mods[p] = Array.from(state.modulesByPillar[p]); });
    var done = state.submitState === "success";
    return {
      v: 2, step: state.step, industries: Array.from(state.industries), pillars: Array.from(state.pillars),
      modules: mods, submitted: done,
      // The email is only kept while it still needs submitting (a failed POST,
      // a reload); once the lead is saved it is not left in the browser.
      email: done ? "" : state.lead.work_email, consent: done ? false : state.consent
    };
  }

  function persist() {
    try { window.sessionStorage.setItem(STORE_KEY, JSON.stringify(snapshot())); } catch (e) { /* storage unavailable */ }
  }

  function clearStore() {
    try { window.sessionStorage.removeItem(STORE_KEY); } catch (e) { /* storage unavailable */ }
  }

  function keepKnown(list, allowed) {
    return (Array.isArray(list) ? list : []).filter(function (x) { return allowed.indexOf(x) !== -1; });
  }

  // Applies a saved or shared selection, dropping anything outside the known vocabulary.
  function applySelection(sel) {
    state.industries = new Set(keepKnown(sel.industries, INDUSTRIES));
    state.pillars = new Set(keepKnown(sel.pillars, PILLARS));
    state.modulesByPillar = {};
    Object.keys(sel.modules || {}).forEach(function (p) {
      if (!state.pillars.has(p) || !MODULES_BY_PILLAR[p]) return;
      var kept = keepKnown(sel.modules[p], MODULES_BY_PILLAR[p]);
      if (kept.length) state.modulesByPillar[p] = new Set(kept);
    });
  }

  function restore() {
    var snap = null;
    try { snap = JSON.parse(window.sessionStorage.getItem(STORE_KEY) || "null"); } catch (e) { snap = null; }
    if (!snap || snap.v !== 2) return;
    applySelection(snap);
    state.lead.work_email = typeof snap.email === "string" ? snap.email.slice(0, 255) : "";
    state.consent = snap.consent === true;
    if (snap.submitted === true) state.submitState = "success";
    var s = parseInt(snap.step, 10);
    state.step = (s >= 0 && s <= 6) ? s : 0;
  }

  // ── Share link: the selection travels in the URL hash, validated on the way in ──
  // #v=1&i=Name~Name&p=Name~Name&m=Pillar!Module~Pillar!Module (each name URI-encoded)
  function encList(list) { return list.map(encodeURIComponent).join("~"); }
  function decList(s) { return s ? s.split("~").map(function (x) { try { return decodeURIComponent(x); } catch (e) { return ""; } }) : []; }

  function selectionToHash() {
    var mods = [];
    PILLARS.forEach(function (p) {
      var set = state.modulesByPillar[p];
      if (set) set.forEach(function (m) { mods.push(encodeURIComponent(p) + "!" + encodeURIComponent(m)); });
    });
    return "#v=1&i=" + encList(Array.from(state.industries)) + "&p=" + encList(Array.from(state.pillars)) + "&m=" + mods.join("~");
  }

  function parseSelectionHash(hash) {
    if (!hash || hash.indexOf("#v=1") !== 0) return null;
    var params;
    try { params = new URLSearchParams(hash.slice(1)); } catch (e) { return null; }
    var out = { industries: decList(params.get("i") || ""), pillars: decList(params.get("p") || ""), modules: {} };
    (params.get("m") || "").split("~").forEach(function (pair) {
      var i = pair.indexOf("!");
      if (i < 1) return;
      var p, m;
      try { p = decodeURIComponent(pair.slice(0, i)); m = decodeURIComponent(pair.slice(i + 1)); } catch (e) { return; }
      (out.modules[p] = out.modules[p] || []).push(m);
    });
    return out;
  }

  // ── Data loading ──────────────────────────────────────────────────────────
  function fetchJson(url, ms) {
    return new Promise(function (resolve, reject) {
      var ctl = ("AbortController" in window) ? new AbortController() : null;
      var timer = window.setTimeout(function () {
        if (ctl) ctl.abort();
        var e = new Error("timeout"); e.timedOut = true; reject(e);
      }, ms);
      fetch(url, ctl ? { signal: ctl.signal } : undefined).then(function (r) {
        window.clearTimeout(timer);
        if (!r.ok) { var e = new Error("http " + r.status); e.status = r.status; throw e; }
        return r.json();
      }).then(resolve, function (e) { window.clearTimeout(timer); reject(e); });
    });
  }

  // Counts changes per (pillar, module) from the loaded catalogue; also pre-computes
  // each row's InfoBeans priority once.
  function prepareData() {
    var counts = {};
    state.catalogue.changes.forEach(function (row) {
      row._prio = prioritize(row);
      var um = row.ui_modules || {};
      Object.keys(um).forEach(function (p) {
        counts[p] = counts[p] || {};
        um[p].forEach(function (m) { counts[p][m] = (counts[p][m] || 0) + 1; });
      });
    });
    state.moduleCounts = counts;
    memo.sig = null;
  }

  function needsData(step) { return step === 3 || step >= 5; }

  function onDataSettled() {
    window.clearTimeout(slowTimer);
    if (needsData(state.step)) render({ keepScroll: true, noFocus: true });
  }

  function loadData(force) {
    if (state.dataStatus === "loading") return state.dataPromise;
    if (state.dataStatus === "ready" && !force) return state.dataPromise;
    state.dataStatus = "loading";
    state.dataError = "";
    state.dataSlow = false;
    window.clearTimeout(slowTimer);
    slowTimer = window.setTimeout(function () {
      state.dataSlow = true;
      var el = document.getElementById("evt-slow");
      if (el) el.hidden = false;
    }, 8000);
    state.dataPromise = Promise.all([
      fetchJson(CAT_URL, 45000),
      // The industry notes are a nicety: if only they fail, the page still works.
      fetchJson(REL_URL, 20000).catch(function () { return null; })
    ]).then(function (r) {
      state.catalogue = r[0];
      state.relevance = r[1] || {};
      prepareData();
      state.dataStatus = "ready";
      onDataSettled();
    }).catch(function (e) {
      state.dataStatus = "error";
      state.dataError = e && e.timedOut
        ? "The release catalogue is taking too long to load."
        : "Could not load the 26D release catalogue.";
      onDataSettled();
    });
    return state.dataPromise;
  }

  // ── Browser history: each step change is an entry, so Back steps back through the wizard ──
  function historyState() { return { evt: 1, step: state.step, detail: state.detailChangeId || null }; }

  function pushHistory() {
    try { window.history.pushState(historyState(), "", window.location.pathname + window.location.search); } catch (e) { /* history unavailable */ }
  }

  function replaceHistory() {
    try { window.history.replaceState(historyState(), "", window.location.pathname + window.location.search); } catch (e) { /* history unavailable */ }
  }

  function saveScrollInHistory() {
    try {
      var cur = window.history.state;
      if (cur && cur.evt) window.history.replaceState({ evt: 1, step: cur.step, detail: cur.detail || null, y: window.pageYOffset }, "");
    } catch (e) { /* history unavailable */ }
  }

  function go(step, opts) {
    opts = opts || {};
    saveScrollInHistory();
    state.step = step;
    state.detailChangeId = opts.detail || null;
    if (!opts.keepFilter) state.resultsFilter = null;
    persist();
    pushHistory();
    render({});
  }

  window.addEventListener("popstate", function (e) {
    var st = e.state;
    if (!st || !st.evt) return;
    state.step = st.step;
    state.detailChangeId = st.detail || null;
    render({ restoreY: typeof st.y === "number" ? st.y : 0 });
  });

  // ── Render dispatch ──────────────────────────────────────────────────────
  function render(opts) {
    opts = opts || {};
    if (state.step >= 5 && state.submitState !== "success") state.step = 4;   // results only after a saved lead
    var html;
    if (state.step === 0) {
      html = renderWelcome();
    } else {
      html = renderProgress();
      if (needsData(state.step) && state.dataStatus !== "ready") {
        if (state.dataStatus === "idle") loadData(false);
        html += renderDataGate();
      } else if (state.step === 1) html += renderStep1();
      else if (state.step === 2) html += renderStep2();
      else if (state.step === 3) html += renderStep3();
      else if (state.step === 4) html += renderStep4();
      else if (state.step === 5) html += renderStep5();
      else html += renderStep6();
    }
    app.innerHTML = html;
    app.className = "evt-app" + (state.step === 0 || state.step >= 5 ? " evt-wide" : "");
    syncChrome();
    afterRender(opts);
  }

  function afterRender(opts) {
    var changed = renderedStep !== state.step || renderedDetail !== state.detailChangeId;
    renderedStep = state.step;
    renderedDetail = state.detailChangeId;
    document.title = (state.step === 0 ? "" : (state.detailChangeId ? "Change detail" : STEP_LABELS[state.step - 1]) + " — ") + BASE_TITLE;
    if (typeof opts.restoreY === "number") {
      jumpTo(opts.restoreY);
    } else if (changed && !opts.keepScroll) {
      jumpTo(0);
    }
    if (changed && !opts.noFocus) {
      var target = null;
      // Coming back from a change's page: put focus on the card it was opened from.
      if (state.step === 5 && !state.detailChangeId && state.lastOpenedId) {
        target = app.querySelector('.evt-card-link' + attrSel("data-id", state.lastOpenedId));
        state.lastOpenedId = null;
      }
      target = target || document.getElementById("evt-heading");
      if (target && target.focus) { try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); } }
    }
  }

  // ── Welcome ──────────────────────────────────────────────────────────────
  function renderWelcome() {
    function benefit(n, title, body) {
      return '<div class="evt-welcome-benefit"><span class="evt-welcome-num">' + n + "</span>" +
        "<h2>" + esc(title) + "</h2><p>" + esc(body) + "</p></div>";
    }
    var flow = '<div class="evt-flow" aria-hidden="true">' +
      '<span class="evt-flow-node">What changed</span><span class="evt-flow-line"></span>' +
      '<span class="evt-flow-node">What matters to you</span><span class="evt-flow-line"></span>' +
      '<span class="evt-flow-node evt-flow-node-end">What to do next</span></div>';
    return '<div class="evt-welcome">' +
      '<span class="evt-eyebrow">Oracle Fusion 26D</span>' +
      '<h1 class="evt-welcome-h1" id="evt-heading" tabindex="-1">Let\u2019s look at what changed, and what matters to you.</h1>' +
      '<p class="evt-welcome-lead">Oracle Fusion keeps evolving. We\u2019ll help you cut through the latest update, ' +
      "focus on the areas your business uses, and see what may be worth reviewing first.</p>" +
      '<p class="evt-welcome-lead">We\u2019ve already brought the published release information. Tell us which parts of Fusion ' +
      "you use, and we\u2019ll show you what changed and how InfoBeans can help you move from release information to action.</p>" +
      (state.sharedNote ? '<p class="evt-shared-note" role="note">' + esc(state.sharedNote) + "</p>" : "") +
      flow +
      '<button type="button" class="evt-btn evt-welcome-cta" id="evt-start" data-act="start">' +
      (hasProgress() && !state.sharedNote ? "Continue where I left off" : "Show me what changed") + " \u2192</button>" +
      '<div class="evt-welcome-benefits">' +
      benefit("01", "Find what matters to your business", "Narrow the release information to the Fusion pillars and modules your organisation uses.") +
      benefit("02", "Understand what to review first", "Explore relevant changes, published enablement requirements and potential implications for your business processes.") +
      benefit("03", "Spend less time working through the release", "See how InfoBeans can help connect release analysis, impact assessment and focused validation.") +
      "</div></div>";
  }

  function hasProgress() { return state.industries.size > 0 || state.pillars.size > 0; }

  // Skeleton while the catalogue loads, a message with Retry if it could not.
  function renderDataGate() {
    if (state.dataStatus === "error") {
      return '<div class="evt-error" role="alert"><h1 class="evt-h1" id="evt-heading" tabindex="-1">' + esc(state.dataError) + "</h1>" +
        '<p class="evt-sub">Check your connection and try again. Your selections are saved.</p>' +
        '<div class="evt-nav-row"><button type="button" class="evt-btn evt-btn-outline" data-act="back">Back</button>' +
        '<button type="button" class="evt-btn" id="evt-retry" data-act="retry-data">Try again</button></div></div>';
    }
    return '<div class="evt-loading" role="status">' +
      '<h1 class="evt-h1" id="evt-heading" tabindex="-1">Loading the 26D release catalogue\u2026</h1>' +
      '<div class="evt-skeleton" aria-hidden="true"><i></i><i></i><i></i><i></i></div>' +
      '<p class="evt-sub evt-slow" id="evt-slow"' + (state.dataSlow ? "" : " hidden") + '>This is a large file and your connection looks slow. Still working\u2026</p>' +
      "</div>";
  }

  function renderProgress() {
    var segs = "";
    for (var i = 1; i <= 6; i++) {
      var cls = i < state.step ? "is-done" : (i === state.step ? "is-active" : "");
      segs += '<div class="evt-progress-seg ' + cls + '"></div>';
    }
    var label = "Step " + state.step + " of 6: " + STEP_LABELS[state.step - 1];
    return '<div class="evt-progress" role="progressbar" aria-label="Progress" aria-valuemin="1" aria-valuemax="6" aria-valuenow="' +
      state.step + '" aria-valuetext="' + esc(label) + '">' + segs + "</div>" +
      '<div class="evt-step-label" aria-hidden="true">Step ' + state.step + " of 6 \u2014 " + esc(STEP_LABELS[state.step - 1]) + "</div>";
  }

  function chip(kind, label, value, pillar, pressed, extra) {
    return '<button type="button" class="evt-chip" data-act="chip" data-kind="' + kind + '" data-value="' + esc(value) + '"' +
      (pillar ? ' data-pillar="' + esc(pillar) + '"' : "") + ' aria-pressed="' + (pressed ? "true" : "false") + '">' +
      '<span class="evt-chip-check" aria-hidden="true">' + CHECK_SVG + "</span>" +
      '<span class="evt-chip-text"><span class="evt-chip-label">' + esc(label) + "</span>" + (extra || "") + "</span></button>";
  }

  function navRow(nextDisabled) {
    return '<div class="evt-nav-row"><button type="button" class="evt-btn evt-btn-outline" data-act="back">Back</button>' +
      '<button type="button" class="evt-btn" id="evt-next" data-act="next"' + (nextDisabled ? " disabled" : "") + ">Continue</button></div>";
  }

  // ── Step 1: industry ─────────────────────────────────────────────────────
  function renderStep1() {
    var chips = INDUSTRIES.map(function (ind) {
      return chip("industry", ind, ind, "", state.industries.has(ind));
    }).join("");
    return (
      '<h1 class="evt-h1" id="evt-heading" tabindex="-1">What does Oracle Fusion 26D mean for your business?</h1>' +
      '<p class="evt-sub">Explore the new capabilities and changes most relevant to your Fusion environment. ' +
      "Choose your industry to start your release impact view. You can pick more than one.</p>" +
      '<div class="evt-chip-grid" role="group" aria-label="Select one or more industries">' + chips + "</div>" +
      '<p class="evt-count" id="evt-count" aria-live="polite"></p>' +
      navRow(state.industries.size === 0)
    );
  }

  // ── Step 2: pillars ──────────────────────────────────────────────────────
  function renderStep2() {
    var chips = PILLARS.map(function (p) {
      var extra = VERIFIED_PILLARS[p] ? "" : '<span class="evt-chip-count">preview: no verified content yet</span>';
      return chip("pillar", p, p, "", state.pillars.has(p), extra);
    }).join("");
    return (
      '<h1 class="evt-h1" id="evt-heading" tabindex="-1">Which Fusion pillars do you run?</h1>' +
      '<p class="evt-sub">Select all that apply. CX and EPM are shown for completeness \u2014 verified 26D ' +
      "content for those two is still being added, so we\u2019ll note your interest and follow up.</p>" +
      '<div class="evt-chip-grid" role="group" aria-label="Select one or more Fusion pillars">' + chips + "</div>" +
      '<p class="evt-count" id="evt-count" aria-live="polite"></p>' +
      navRow(state.pillars.size === 0)
    );
  }

  // ── Step 3: modules ──────────────────────────────────────────────────────
  function selectedPillars() { return PILLARS.filter(function (p) { return state.pillars.has(p); }); }

  // Modules of a pillar that actually have changes in the loaded catalogue, in the
  // picker's order (most common first). A module with no change is never offered, so
  // a visitor cannot choose something that would only produce an empty result.
  function modulesWithRows(pillar) {
    var counts = state.moduleCounts[pillar] || {};
    return (MODULES_BY_PILLAR[pillar] || []).filter(function (m) { return counts[m] > 0; });
  }

  function modSet(pillar) { return state.modulesByPillar[pillar] || (state.modulesByPillar[pillar] = new Set()); }

  function renderStep3() {
    var html = '<h1 class="evt-h1" id="evt-heading" tabindex="-1">Which modules matter most?</h1>' +
      '<p class="evt-sub">Pick the modules you use. The number on each one is how many 26D changes touch it.</p>';
    selectedPillars().forEach(function (pillar) {
      if (!VERIFIED_PILLARS[pillar]) {
        html += '<div class="evt-pillar-group"><h2 class="evt-module-group-label">' + esc(pillar) + "</h2>" +
          '<p class="evt-gap-note">We haven\u2019t verified 26D release content for ' + esc(pillar) +
          " yet, so there are no modules to choose. We\u2019ll note your interest and follow up once it\u2019s ready.</p></div>";
        return;
      }
      var mods = modulesWithRows(pillar);
      var sel = state.modulesByPillar[pillar] || new Set();
      var counts = state.moduleCounts[pillar] || {};
      html += '<div class="evt-pillar-group" data-pillar-group="' + esc(pillar) + '">' +
        '<div class="evt-pillar-head"><h2 class="evt-module-group-label">' + esc(pillar) + "</h2>" +
        '<span class="evt-pillar-count" data-count-for="' + esc(pillar) + '"></span>' +
        '<span class="evt-pillar-tools"><button type="button" class="evt-link-btn" data-act="pillar-all" data-pillar="' + esc(pillar) +
        '">Select all</button><button type="button" class="evt-link-btn" data-act="pillar-clear" data-pillar="' + esc(pillar) + '">Clear</button></span></div>';
      if (mods.length > MODULE_FILTER_MIN) {
        html += '<label class="evt-filter-label"><span class="evt-sr-only">Filter ' + esc(pillar) + ' modules</span>' +
          '<input type="search" class="evt-filter-input" data-module-filter="' + esc(pillar) + '" placeholder="Filter ' +
          esc(pillar) + ' modules" autocomplete="off" autocapitalize="none" spellcheck="false"></label>';
      }
      html += '<div class="evt-chip-grid" role="group" aria-label="Select ' + esc(pillar) + ' modules">' +
        mods.map(function (m) {
          return chip("module", m, m, pillar, sel.has(m),
            '<span class="evt-chip-count">' + plural(counts[m], "change", "changes") + "</span>");
        }).join("") + "</div>" +
        '<p class="evt-empty-filter" hidden>No module matches that filter.</p></div>';
    });
    html += '<p class="evt-warn" id="evt-warn" role="status"></p>';
    html += navRow(true);
    return html;
  }

  function canContinueStep3() {
    var verified = selectedPillars().filter(function (p) { return VERIFIED_PILLARS[p]; });
    if (!verified.length) return state.pillars.size > 0;   // only CX / EPM chosen: nothing to pick
    return verified.some(function (p) { return state.modulesByPillar[p] && state.modulesByPillar[p].size > 0; });
  }

  // Updates counts, warnings and the Continue button in place after any selection change.
  function syncChrome() {
    var next = document.getElementById("evt-next");
    var count = document.getElementById("evt-count");
    if (state.step === 1) {
      if (next) next.disabled = state.industries.size === 0;
      if (count) count.textContent = state.industries.size ? state.industries.size + " selected" : "";
    } else if (state.step === 2) {
      if (next) next.disabled = state.pillars.size === 0;
      if (count) count.textContent = state.pillars.size ? state.pillars.size + " selected" : "";
    } else if (state.step === 3 && state.dataStatus === "ready") {
      var empties = [];
      selectedPillars().forEach(function (p) {
        if (!VERIFIED_PILLARS[p]) return;
        var n = state.modulesByPillar[p] ? state.modulesByPillar[p].size : 0;
        var total = modulesWithRows(p).length;
        var el = app.querySelector(attrSel("data-count-for", p));
        if (el) el.textContent = n + " of " + total + " selected";
        if (!n) empties.push(p);
      });
      if (next) next.disabled = !canContinueStep3();
      var warn = document.getElementById("evt-warn");
      if (warn) {
        warn.textContent = empties.length && canContinueStep3()
          ? "No modules chosen for " + empties.join(" and ") + " yet, so " + (empties.length > 1 ? "they" : "it") + " won\u2019t appear in your results."
          : "";
      }
    }
  }

  function toggleChip(btn) {
    var kind = btn.getAttribute("data-kind");
    var value = btn.getAttribute("data-value");
    var set;
    if (kind === "industry") set = state.industries;
    else if (kind === "pillar") set = state.pillars;
    else set = modSet(btn.getAttribute("data-pillar"));
    var on = !set.has(value);
    if (on) set.add(value); else set.delete(value);
    if (kind === "pillar" && !on) delete state.modulesByPillar[value];
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    syncChrome();
    persist();
  }

  function setPillarModules(pillar, on) {
    var group = app.querySelector(attrSel("data-pillar-group", pillar));
    if (!group) return;
    var set = modSet(pillar);
    var chips = group.querySelectorAll(".evt-chip");
    for (var i = 0; i < chips.length; i++) {
      if (chips[i].hidden) continue;                     // a filter hides it: leave it alone
      var v = chips[i].getAttribute("data-value");
      if (on) set.add(v); else set.delete(v);
      chips[i].setAttribute("aria-pressed", on ? "true" : "false");
    }
    syncChrome();
    persist();
  }

  function applyModuleFilter(input) {
    var pillar = input.getAttribute("data-module-filter");
    var q = input.value.trim().toLowerCase();
    var group = app.querySelector(attrSel("data-pillar-group", pillar));
    if (!group) return;
    var chips = group.querySelectorAll(".evt-chip");
    var shown = 0;
    for (var i = 0; i < chips.length; i++) {
      var label = chips[i].querySelector(".evt-chip-label").textContent.toLowerCase();
      var match = !q || label.indexOf(q) !== -1;
      chips[i].hidden = !match;
      if (match) shown++;
    }
    group.querySelector(".evt-empty-filter").hidden = shown !== 0;
  }

  // ── Step 4: lead form ────────────────────────────────────────────────────
  function renderStep4() {
    var l = state.lead;
    var submitting = state.submitState === "submitting";
    return (
      '<h1 class="evt-h1" id="evt-heading" tabindex="-1">Almost there</h1>' +
      '<p class="evt-sub">Your personalised 26D impact view opens on the next screen.</p>' +
      '<form id="evt-lead-form" novalidate' + (submitting ? ' aria-busy="true"' : "") + ">" +
      '<div class="evt-form-field" id="evt-field-work_email">' +
      '<label for="evt-work_email">Work email</label>' +
      '<input type="email" id="evt-work_email" name="email" value="' + esc(l.work_email) + '" autocomplete="email" inputmode="email" ' +
      'autocapitalize="none" autocorrect="off" spellcheck="false" enterkeyhint="go" maxlength="255" aria-describedby="evt-err-work_email" aria-invalid="false">' +
      '<div class="evt-field-error" id="evt-err-work_email"></div></div>' +
      '<div class="evt-consent-block" id="evt-field-consent"><div class="evt-consent-row"><input type="checkbox" id="evt-consent" aria-describedby="evt-err-consent"' + (state.consent ? " checked" : "") + " />" +
      '<label for="evt-consent">I agree that InfoBeans may contact me at this email address about Oracle Fusion and QAVA. ' +
      'See our <a href="privacy.html" target="_blank" rel="noopener">privacy notice<span class="evt-sr-only"> (opens in a new tab)</span></a>.</label></div>' +
      '<div class="evt-field-error" id="evt-err-consent"></div></div>' +
      '<div class="evt-submit-error" id="evt-submit-error" role="alert"></div>' +
      '<div class="evt-nav-row"><button type="button" class="evt-btn evt-btn-outline" data-act="back" id="evt-back"' + (submitting ? " disabled" : "") + ">Back</button>" +
      '<button type="submit" class="evt-btn" id="evt-submit"' + (submitting ? " disabled" : "") + ">" + submitLabel() + "</button></div>" +
      "</form>"
    );
  }

  function submitLabel() {
    if (state.submitState === "submitting") return "Saving\u2026";
    return state.submitState === "error" ? "Try again" : "Show my 26D impact view";
  }

  function setFieldError(key, message) {
    var field = document.getElementById("evt-field-" + key);
    var err = document.getElementById("evt-err-" + key);
    var input = document.getElementById(key === "consent" ? "evt-consent" : "evt-" + key);
    if (field) field.className = (key === "consent" ? "evt-consent-block" : "evt-form-field") + (message ? " has-error" : "");
    if (err) err.textContent = message || "";
    if (input) input.setAttribute("aria-invalid", message ? "true" : "false");
  }

  // Repaints only the submit button and error line, so what the visitor typed is never disturbed.
  function paintSubmit() {
    var btn = document.getElementById("evt-submit");
    var back = document.getElementById("evt-back");
    var form = document.getElementById("evt-lead-form");
    var err = document.getElementById("evt-submit-error");
    var submitting = state.submitState === "submitting";
    if (btn) { btn.disabled = submitting; btn.textContent = submitLabel(); }
    if (back) back.disabled = submitting;
    if (form) { if (submitting) form.setAttribute("aria-busy", "true"); else form.removeAttribute("aria-busy"); }
    if (err) err.textContent = state.submitError || "";
  }

  function validateLead() {
    var email = state.lead.work_email.trim();
    var errs = {};
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) errs.work_email = "Enter a valid work email address, for example name@company.com.";
    if (!state.consent) errs.consent = "Tick the box to continue.";
    state.fieldErrors = errs;
    setFieldError("work_email", errs.work_email || "");
    setFieldError("consent", errs.consent || "");
    if (errs.work_email) { document.getElementById("evt-work_email").focus(); }
    else if (errs.consent) { document.getElementById("evt-consent").focus(); }
    return Object.keys(errs).length === 0;
  }

  // FastAPI returns `detail` as a plain string for a route's own HTTPException,
  // but as an ARRAY of {msg, loc, ...} objects for a Pydantic validation
  // failure (422) — stringifying that array directly gives "[object
  // Object],[object Object]" instead of a readable message.
  function formatApiError(detail) {
    if (!detail) return "";
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map(function (d) { return d && d.msg ? d.msg : ""; }).filter(Boolean).join(" ");
    }
    return "";
  }

  function leadErrorMessage(err) {
    var keep = " Your answers are saved here \u2014 nothing has been lost.";
    if (err && err.timedOut) return "This is taking longer than expected." + keep;
    if (window.navigator && window.navigator.onLine === false) return "You look to be offline. Check your connection, then try again." + keep;
    if (err && err.status === 429) return "Too many submissions from this device just now. Wait a minute, then try again." + keep;
    if (err && err.status >= 500) return "Something went wrong on our side." + keep;
    if (err && err.status === 422) return "We couldn’t accept those details. Check your email address, then try again." + keep;
    if (err && err.status >= 400 && err.apiMessage) return err.apiMessage + keep;
    return "Could not save your details. Check your connection and try again." + keep;
  }

  function postLead(payload, ms) {
    return new Promise(function (resolve, reject) {
      var ctl = ("AbortController" in window) ? new AbortController() : null;
      var timer = window.setTimeout(function () {
        if (ctl) ctl.abort();
        var e = new Error("timeout"); e.timedOut = true; reject(e);
      }, ms);
      fetch(LEAD_URL, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
        signal: ctl ? ctl.signal : undefined
      }).then(function (r) {
        window.clearTimeout(timer);
        if (r.ok) return r.json().then(resolve);
        return r.json().catch(function () { return {}; }).then(function (b) {
          var e = new Error("http " + r.status); e.status = r.status; e.apiMessage = formatApiError(b && b.detail); reject(e);
        });
      }).catch(function (e) { window.clearTimeout(timer); reject(e); });
    });
  }

  function buildLeadPayload() {
    var allModules = new Set();
    Object.keys(state.modulesByPillar).forEach(function (p) {
      state.modulesByPillar[p].forEach(function (m) { allModules.add(m); });
    });
    var shownIds = [];
    if (state.dataStatus === "ready") {
      Object.keys(getResults().res.totalRows).forEach(function (id) { shownIds.push(id); });
    }
    return {
      work_email: state.lead.work_email.trim(),
      industries: Array.from(state.industries),
      pillars: Array.from(state.pillars),
      modules: Array.from(allModules),
      consent: true,
      shown_change_ids: shownIds.slice(0, 200)
    };
  }

  function submitLead() {
    if (state.submitState === "submitting") return;
    if (!validateLead()) { announce("Please fix the highlighted fields."); return; }
    state.submitState = "submitting";
    state.submitError = "";
    paintSubmit();
    // If the catalogue is still on its way, wait for it so the lead records what was shown.
    // If it failed to load, the lead is still saved (with no list of shown changes).
    var ready = state.dataStatus === "loading" ? state.dataPromise : Promise.resolve();
    ready.then(function () { return postLead(buildLeadPayload(), 20000); }).then(function () {
      state.submitState = "success";
      // VAPT-038: the lead is saved, so the contact details are dropped from
      // memory as well as from sessionStorage; Back on a kiosk shows an empty form.
      state.lead = { work_email: "" };
      state.consent = false;
      state.fieldErrors = {};
      persist();
      go(5);
    }).catch(function (err) {
      state.submitState = "error";
      state.submitError = leadErrorMessage(err);
      paintSubmit();
      var btn = document.getElementById("evt-submit");
      if (btn) btn.focus();
    });
  }

  // ── Results data ─────────────────────────────────────────────────────────
  function matchingRows(pillar, modules) {
    return state.catalogue.changes.filter(function (row) {
      var rowMods = (row.ui_modules || {})[pillar];
      if (!rowMods) return false;
      return rowMods.some(function (m) { return modules.has(m); });
    });
  }

  function selectionSig() {
    var parts = [];
    selectedPillars().forEach(function (p) {
      var s = state.modulesByPillar[p];
      parts.push(p + ":" + (s ? Array.from(s).sort().join("|") : ""));
    });
    return parts.join(";");
  }

  function computeResults() {
    var groups = [];       // {pillar, modules[], rows[]}
    var totalRows = {};    // id -> row object, deduped across groups
    var aiCount = 0, redwoodCount = 0, optInCount = 0, actionCount = 0;
    var unverifiedPillars = [];
    var pillarsWithNothing = [];

    selectedPillars().forEach(function (pillar) {
      // An unverified pillar is always reported, even when no module was picked
      // (there are none to pick), so it never silently disappears from the results.
      if (!VERIFIED_PILLARS[pillar]) { unverifiedPillars.push(pillar); return; }
      var sel = state.modulesByPillar[pillar] || new Set();
      if (!sel.size) { pillarsWithNothing.push(pillar); return; }
      var rows = matchingRows(pillar, sel);
      rows.forEach(function (r) {
        if (!totalRows[r.id]) {
          totalRows[r.id] = r;
          if (r.is_ai_related) aiCount++;
          if (r.is_redwood) redwoodCount++;
          // Opt-in REQUIRED (Oracle's `oe` field) — a broader, more commonly
          // populated signal than opt_in_ends_26d (only 19 of 643 changes
          // sitewide), so a narrow module selection is less likely to show a
          // misleading "0" here.
          if (r.opt_in_required) optInCount++;
          if (needsAction(r)) actionCount++;
        }
      });
      // Agentic and Redwood changes first, otherwise in the catalogue's order.
      rows = rows.slice().sort(function (a, b) {
        return (b.is_agentic || b.is_redwood ? 1 : 0) - (a.is_agentic || a.is_redwood ? 1 : 0);
      });
      groups.push({ pillar: pillar, modules: Array.from(sel), rows: rows });
    });

    return {
      groups: groups, totalRows: totalRows, totalCount: Object.keys(totalRows).length,
      aiCount: aiCount, redwoodCount: redwoodCount, optInCount: optInCount,
      actionCount: actionCount, unverifiedPillars: unverifiedPillars, pillarsWithNothing: pillarsWithNothing
    };
  }

  // Results and chart data for the current selection, computed once per selection.
  function getResults() {
    var sig = selectionSig();
    if (memo.sig !== sig || !memo.res) {
      memo.sig = sig;
      memo.res = computeResults();
      memo.ins = computeInsights(memo.res.groups, memo.res.totalRows);
    }
    return { res: memo.res, ins: memo.ins };
  }

  // ── Step 5: results ──────────────────────────────────────────────────────
  function renderStep5() {
    var both = getResults();
    var res = both.res, insights = both.ins;
    var groups = res.groups, totalRows = res.totalRows, totalCount = res.totalCount;
    lists = {};

    if (state.detailChangeId && totalRows[state.detailChangeId]) {
      return renderDetailPage(totalRows[state.detailChangeId]);
    }
    state.detailChangeId = null;

    var html = "";
    html += renderHero(totalCount, res.aiCount, res.redwoodCount, res.optInCount, insights.severityCounts);
    html += renderActions();
    html += '<div class="evt-cta-band"><div><h2>Knowing what changed is the start.</h2>' +
      "<p>See what the rest of the work looks like for your selections, and where InfoBeans can help reduce it.</p></div>" +
      '<button type="button" class="evt-btn" id="evt-to-closing" data-act="to-closing">See how InfoBeans can help \u2192</button></div>';
    html += '<div class="evt-legend" role="note"><b>How to read this page.</b> ' +
      "<span><i class=\"evt-legend-dot evt-legend-oracle\"></i><b>Oracle documents:</b> what changed, Oracle\u2019s own classification and setup requirements, with a link to the source.</span>" +
      "<span><i class=\"evt-legend-dot evt-legend-ib\"></i><b>May be relevant:</b> InfoBeans\u2019 view, based only on the modules you selected.</span>" +
      "<span><i class=\"evt-legend-dot evt-legend-confirm\"></i><b>Still to confirm:</b> impact on your own configuration, extensions, integrations, roles and processes.</span></div>";

    if (totalCount) {
      html += '<div class="evt-section-head"><span class="evt-eyebrow">Where to focus</span>' +
        "<h2>Your 26D impact, at a glance</h2></div>";
      html += renderKpiStrip(insights.severityCounts, totalCount);
      html += '<div class="evt-charts-grid">' +
        renderModuleBarChart(insights.moduleBuckets) +
        renderDonutChart("Enablement action", "Oracle", insights.enablementBuckets, "enablement",
          "What Oracle says you need to do to turn each change on.") +
        "</div>";
      html += '<div class="evt-charts-grid">' +
        renderDonutChart("Scale of impact", "Oracle", insights.impactBuckets, "impact",
          "Oracle's own published impact classification for each change.") +
        renderDonutChart("Priority", "InfoBeans", insights.severityBuckets, "severity",
          "Our assessment, not Oracle's \u2014 see the rule under the module chart.") +
        "</div>";
    }

    if (res.unverifiedPillars.length) {
      html += '<div class="evt-gap-note"><b>' + esc(res.unverifiedPillars.join(" and ")) + "</b>: we haven't yet " +
        "verified 26D release content for " + (res.unverifiedPillars.length > 1 ? "these pillars" : "this pillar") +
        ". Ask our team at the booth for a manual briefing, or leave your details and we'll follow up once it's ready.</div>";
    }
    if (res.pillarsWithNothing.length) {
      html += '<div class="evt-gap-note"><b>' + esc(res.pillarsWithNothing.join(" and ")) + "</b>: you didn\u2019t choose any modules, " +
        "so nothing is shown for " + (res.pillarsWithNothing.length > 1 ? "them" : "it") + ". Use \u201cChange selections\u201d to add some.</div>";
    }
    if (!totalCount && !res.unverifiedPillars.length) {
      html += '<div class="evt-gap-note">No verified 26D changes match your selections. Use \u201cChange selections\u201d to widen them.</div>';
    }

    html += '<div id="evt-detail-anchor"></div>';
    if (totalCount) {
      html += '<div class="evt-section-head"><span class="evt-eyebrow">Change by change</span>' +
        '<h2 id="evt-list-heading" tabindex="-1">' + (state.resultsFilter ? "Filtered changes" : "Every relevant change, grouped by module") +
        "</h2></div>";
    }

    if (state.resultsFilter) {
      html += renderFilteredList(totalRows, state.resultsFilter);
    } else {
      groups.forEach(function (g, gi) {
        if (!g.rows.length) return;
        var key = "g" + gi;
        html += '<div class="evt-module-group"><div class="evt-module-group-head">' +
          "<h3>" + esc(g.pillar) + " \u2014 " + esc(g.modules.join(", ")) + "</h3>" +
          '<span class="evt-module-group-count">' + plural(g.rows.length, "change", "changes") + "</span></div>";
        html += renderRelevanceNote(g.pillar, g.modules);
        html += renderCardList(key, g.rows, PAGE_GROUP);
        html += "</div>";
      });
    }

    html += '<div class="evt-nav-row evt-nav-end"><button type="button" class="evt-btn evt-btn-outline" id="evt-change-selections" data-act="change-selections">Change selections</button>' +
      '<button type="button" class="evt-btn evt-btn-outline" id="evt-start-over" data-act="start-over">Start another search</button></div>';
    return html;
  }

  // Share the starting point (not the results: those open only after the details step) or take a copy away.
  function renderActions() {
    return '<div class="evt-actions" role="group" aria-label="Share or save your view">' +
      '<button type="button" class="evt-btn evt-btn-outline evt-btn-sm" data-act="share">Share these selections</button>' +
      '<button type="button" class="evt-btn evt-btn-outline evt-btn-sm" data-act="print">Print or save as PDF</button>' +
      '<span class="evt-action-status" id="evt-action-status" role="status"></span></div>';
  }

  // ── Step 6: how InfoBeans can save your team time ─────────────────────────
  function computeEstimate(res, sev) {
    var hm = sev.High + sev.Medium;
    var consult = res.totalCount * EST_HOURS.triage + hm * EST_HOURS.assess;
    var testing = hm * EST_HOURS.validate;
    var leads = res.actionCount * EST_HOURS.adopt;
    var saved = consult * QAVA_REVIEW_REDUCTION + testing * QAVA_TEST_REDUCTION + leads * QAVA_REVIEW_REDUCTION;
    return { consult: consult * QAVA_REVIEW_REDUCTION, testing: testing * QAVA_TEST_REDUCTION,
      leads: leads * QAVA_REVIEW_REDUCTION, saved: saved };
  }

  function tile(n, label) {
    return '<div class="evt-stat-tile"><b>' + esc(n) + "</b><span>" + esc(label) + "</span></div>";
  }

  function renderStep6() {
    var both = getResults();
    var res = both.res;
    var sev = both.ins.severityCounts;
    var html = '<div class="evt-hero"><div class="evt-hero-top"><span class="evt-eyebrow evt-eyebrow-on-dark">How InfoBeans can help</span>' +
      '<span class="evt-qava-pill">' + QAVA_MARK + " Powered by QAVA</span></div>" +
      '<h1 class="evt-hero-headline" id="evt-heading" tabindex="-1">Knowing what changed is the start. Knowing what to do next is where the time is saved.</h1></div>';

    if (res.totalCount) {
      var live = res.groups.filter(function (g) { return g.rows.length; });
      html += '<div class="evt-section-head"><span class="evt-eyebrow">Your scope</span><h2>Based on your selections</h2></div>' +
        '<div class="evt-stat-tiles">' +
        live.map(function (g) { return tile(g.rows.length, g.pillar + " changes"); }).join("") +
        (res.optInCount ? tile(res.optInCount, "need an opt-in decision") : "") +
        (res.actionCount ? tile(res.actionCount, "with setup to review") : "") +
        (res.aiCount ? tile(res.aiCount, "AI or agent changes") : "") +
        (res.redwoodCount ? tile(res.redwoodCount, "Redwood changes") : "") +
        (sev.High ? tile(sev.High, "high priority to validate first") : "") +
        "</div>";

      var hm = sev.High + sev.Medium;
      html += '<ol class="evt-process">' +
        [["Review changes", res.totalCount + " to read"],
         ["Assess relevance", hm + " high or medium"],
         ["Identify dependencies", live.length + (live.length === 1 ? " pillar" : " pillars")],
         ["Focus validation", sev.High + " high priority"],
         ["Plan adoption", res.actionCount + " with setup"]
        ].map(function (s, i) {
          return '<li class="evt-process-step"><span class="evt-process-n" aria-hidden="true">' + (i + 1) + "</span><b>" +
            esc(s[0]) + "</b><span>" + esc(s[1]) + "</span></li>";
        }).join("") + "</ol>";

      var e = computeEstimate(res, sev);
      html += '<div class="evt-section-head"><span class="evt-eyebrow">Illustrative estimate, not a measurement</span><h2>Your potential time saving</h2></div>' +
        '<div class="evt-est-hero"><div class="evt-est-big"><b>About ' + esc(Math.round(e.saved).toLocaleString("en-US")) + ' hours</b>' +
        "<span>roughly " + esc((Math.round(e.saved / 40 * 10) / 10).toLocaleString("en-US")) +
        " person-weeks of effort that could come out of this release with QAVA, if the assumptions below hold for your team</span></div>" +
        '<div class="evt-est-roles">' +
        tile(Math.round(e.consult).toLocaleString("en-US") + " hrs", "Consultants: release review and impact assessment") +
        tile(Math.round(e.testing).toLocaleString("en-US") + " hrs", "Testing team: regression planning and validation") +
        tile(Math.round(e.leads).toLocaleString("en-US") + " hrs", "Release leads: setup and adoption decisions") +
        "</div></div>" +
        '<p class="evt-est-method"><b>How this is calculated.</b> It is an illustration for your ' + res.totalCount + " changes, not a guarantee and not measured on your environment. It assumes " +
        EST_HOURS.triage * 60 + " minutes to triage each change, " + EST_HOURS.assess + " hours to assess and " + EST_HOURS.validate +
        " hours to plan validation for each high or medium priority change, and " + EST_HOURS.adopt +
        " hours per change needing setup, reduced by the " + Math.round(QAVA_REVIEW_REDUCTION * 100) +
        "% faster release validation and " + Math.round(QAVA_TEST_REDUCTION * 100) +
        "% less testing effort InfoBeans reports from client work. Actual savings depend on your scope and team.</p>";
    } else {
      html += '<div class="evt-gap-note">There are no verified 26D changes to show for your current selections. ' +
        "Go back and change your selections to see a personalised view.</div>";
    }

    function value(title, body) { return '<div class="evt-value-card"><h3>' + esc(title) + "</h3><p>" + esc(body) + "</p></div>"; }
    html += '<div class="evt-section-head"><span class="evt-eyebrow">Where the time goes</span><h2>Four places InfoBeans can reduce the work</h2></div>' +
      '<div class="evt-value-grid">' +
      value("Less time scanning release information", "Start with the Fusion pillars and modules relevant to your organisation, rather than working through every item.") +
      value("More focused impact assessment", "Help assess which changes may affect your processes, configuration, roles, extensions, integrations and reports. Confirmed impact still needs validation in your environment.") +
      value("More targeted testing", "Use impact findings to identify the end-to-end flows and regression scenarios that deserve attention.") +
      value("Faster adoption decisions", "Surface setup, opt-in decisions and ownership earlier, so they can be addressed before go-live.") +
      "</div>";

    html += '<div class="evt-final-cta"><h2>Let\u2019s discuss your next Fusion release.</h2>' +
      "<p>InfoBeans can help you assess what matters to your Fusion environment and plan the work needed to adopt and validate relevant changes.</p>" +
      '<a class="evt-btn evt-btn-link" href="' + esc(QAVA_URL) + '" target="_blank" rel="noopener">Talk to InfoBeans \u2192<span class="evt-sr-only"> (opens in a new tab)</span></a></div>';

    html += '<div class="evt-nav-row evt-nav-end"><button type="button" class="evt-btn evt-btn-outline" data-act="back">Back to results</button>' +
      '<button type="button" class="evt-btn evt-btn-outline" id="evt-change-selections" data-act="change-selections">Change selections</button></div>';
    return html;
  }

  // Builds the data behind every chart on the results page, from the same
  // deduped row set the summary stats use — nothing is counted twice.
  function computeInsights(groups, totalRows) {
    var moduleBuckets = {};     // "Pillar: Module" -> {label, High, Medium, Low, total}
    var enablementBuckets = {}; // Oracle's own oracle_enablement string -> count
    var impactBuckets = {};     // Oracle's own oracle_impact string -> count
    var severityBuckets = { High: 0, Medium: 0, Low: 0 };

    groups.forEach(function (g) {
      g.rows.forEach(function (r) {
        var rowMods = (r.ui_modules || {})[g.pillar] || [];
        var sev = r._prio || prioritize(r);
        rowMods.forEach(function (m) {
          if (g.modules.indexOf(m) === -1) return;
          var key = g.pillar + ": " + m;
          if (!moduleBuckets[key]) moduleBuckets[key] = { label: key, High: 0, Medium: 0, Low: 0, total: 0 };
          moduleBuckets[key][sev]++;
          moduleBuckets[key].total++;
        });
      });
    });

    Object.keys(totalRows).forEach(function (id) {
      var r = totalRows[id];
      severityBuckets[r._prio || prioritize(r)]++;
      var en = r.oracle_enablement || "Not specified by Oracle";
      enablementBuckets[en] = (enablementBuckets[en] || 0) + 1;
      var im = r.oracle_impact || "Not classified by Oracle";
      impactBuckets[im] = (impactBuckets[im] || 0) + 1;
    });

    return {
      moduleBuckets: moduleBuckets,
      enablementBuckets: enablementBuckets,
      impactBuckets: impactBuckets,
      severityCounts: severityBuckets,
      severityBuckets: severityBuckets
    };
  }

  // ── Hero: eyebrow + QAVA badge + executive one-liner + stat strip ──────────
  function renderHero(totalCount, aiCount, redwoodCount, optInCount, severityCounts) {
    var headline;
    if (!totalCount) {
      headline = "No verified 26D changes match your selections yet.";
    } else if (severityCounts.High > 0) {
      headline = totalCount + " Oracle Fusion 26D change" + (totalCount === 1 ? "" : "s") +
        " may affect your business \u2014 " + severityCounts.High + " we'd flag as high priority before go-live.";
    } else {
      headline = totalCount + " Oracle Fusion 26D change" + (totalCount === 1 ? "" : "s") +
        " may affect your business, none flagged as high priority.";
    }
    function stat(n, label) { return '<div class="evt-hero-stat"><b>' + n + "</b><span>" + esc(label) + "</span></div>"; }
    return '<div class="evt-hero">' +
      '<div class="evt-hero-top"><span class="evt-eyebrow evt-eyebrow-on-dark">Your personalized impact view</span>' +
      '<span class="evt-qava-pill">' + QAVA_MARK + " Powered by QAVA</span></div>" +
      '<h1 class="evt-hero-headline" id="evt-heading" tabindex="-1">' + esc(headline) + "</h1>" +
      '<div class="evt-hero-stats">' +
      stat(totalCount, "Relevant changes") +
      stat(aiCount, "AI / agent related") +
      stat(redwoodCount, "Redwood changes") +
      stat(optInCount, "Opt-in required") +
      "</div></div>";
  }

  function chartHead(title, sourceLabel, caption) {
    return '<div class="evt-chart-head"><h3>' + esc(title) + "</h3>" +
      '<span class="evt-source-tag evt-source-' + (sourceLabel === "Oracle" ? "oracle" : "infobeans") + '">' +
      esc(sourceLabel) + "</span></div>" +
      (caption ? '<p class="evt-chart-caption">' + caption + "</p>" : "");
  }

  function filterAttrs(kind, value, label) {
    return ' data-act="filter-results" data-kind="' + esc(kind) + '" data-value="' + esc(value) + '" data-label="' + esc(label) + '"';
  }

  function renderKpiStrip(severityCounts, totalCount) {
    var order = ["High", "Medium", "Low"];
    var tiles = order.map(function (sev) {
      var n = severityCounts[sev];
      var pct = totalCount ? Math.round((n / totalCount) * 100) : 0;
      return '<button type="button" class="evt-kpi-tile evt-kpi-' + sev.toLowerCase() + '"' +
        filterAttrs("severity", sev, "InfoBeans priority: " + sev) + (n ? "" : " disabled") + ">" +
        '<div class="evt-kpi-top"><span class="evt-kpi-dot" style="background:' + SEVERITY_COLOR[sev] + '"></span>' +
        "<span>" + sev + "</span></div>" +
        "<b>" + n + "</b>" +
        '<div class="evt-kpi-bar-track"><div class="evt-kpi-bar-fill" style="width:' + pct + "%;background:" +
        SEVERITY_COLOR[sev] + ';"></div></div>' +
        '<span class="evt-kpi-pct">' + pct + "% of your relevant changes</span></button>";
    }).join("");
    return '<div class="evt-chart-head" style="margin-bottom:10px;"><h3>InfoBeans priority</h3></div>' +
      '<p class="evt-chart-caption">Our assessment, not Oracle\u2019s \u2014 select a box to see those changes. ' +
      "Based only on fields Oracle itself publishes (impact scale, enablement action, agentic flag, opt-in-closing flag).</p>" +
      '<div class="evt-kpi-row">' + tiles + "</div>";
  }

  // ── Impact by module: stacked bar, colored by InfoBeans priority, click to drill in ──
  function renderModuleBarChart(moduleBuckets) {
    var bars = Object.keys(moduleBuckets).map(function (k) { return moduleBuckets[k]; });
    if (!bars.length) return "";
    bars.sort(function (a, b) { return b.total - a.total; });
    var max = Math.max.apply(null, bars.map(function (b) { return b.total; }));
    var shown = state.modbarAll ? bars : bars.slice(0, MODBAR_TOP);
    var rows = shown.map(function (b) {
      var segs = ["High", "Medium", "Low"].map(function (sev) {
        if (!b[sev]) return "";
        var pct = Math.max(3, Math.round((b[sev] / max) * 100));
        return '<div class="evt-module-bar-seg" style="width:' + pct + "%;background:" + SEVERITY_COLOR[sev] + ';"></div>';
      }).join("");
      var spoken = b.label + ": " + plural(b.total, "change", "changes") + " (" + b.High + " high, " + b.Medium + " medium, " + b.Low + " low priority). Show these changes.";
      return '<button type="button" class="evt-module-bar-row"' + filterAttrs("module", b.label, b.label) + ' aria-label="' + esc(spoken) + '">' +
        '<div class="evt-chart-label" aria-hidden="true">' + esc(b.label) + "</div>" +
        '<div class="evt-module-bar-track" aria-hidden="true">' + segs + "</div>" +
        '<div class="evt-chart-count" aria-hidden="true">' + b.total + "</div></button>";
    }).join("");
    var more = bars.length > MODBAR_TOP
      ? '<button type="button" class="evt-link-btn evt-modbar-toggle" data-act="toggle-modbar">' +
        (state.modbarAll ? "Show top " + MODBAR_TOP + " only" : "Show all " + bars.length + " modules") + "</button>" : "";
    return '<div class="evt-chart-card">' +
      chartHead("Impact by module", "InfoBeans",
        "Select a module to see its changes. Color = InfoBeans priority " +
        '(<span style="color:var(--red-dark)">High</span> / <span style="color:var(--amber)">Medium</span> / ' +
        '<span style="color:var(--green)">Low</span>), not an Oracle rating.') +
      rows + more + "</div>";
  }

  // ── Donut (enablement / impact / severity), click a legend row to drill in ──
  function renderDonutChart(title, sourceLabel, buckets, filterKind, caption) {
    var keys = Object.keys(buckets);
    if (!keys.length) return "";
    var entries = keys.map(function (k) { return { label: k, count: buckets[k] }; });
    entries.sort(function (a, b) { return b.count - a.count; });
    var total = entries.reduce(function (s, e) { return s + e.count; }, 0);
    var isSeverity = filterKind === "severity";

    var cursor = 0, stops = [];
    var legend = entries.map(function (e, i) {
      var pct = total ? (e.count / total) * 100 : 0;
      var color = isSeverity ? SEVERITY_COLOR[e.label] : DONUT_PALETTE[i % DONUT_PALETTE.length];
      stops.push(color + " " + cursor + "% " + (cursor + pct) + "%");
      cursor += pct;
      var pctLabel = Math.round(pct) + "%";
      return '<button type="button" class="evt-donut-legend-item"' + filterAttrs(filterKind, e.label, title + ": " + e.label) + ">" +
        '<span class="evt-donut-dot" style="background:' + color + '" aria-hidden="true"></span>' +
        '<span class="evt-donut-legend-label">' + esc(e.label) + "</span>" +
        '<span class="evt-donut-legend-count">' + e.count + " (" + pctLabel + ")</span></button>";
    }).join("");

    return '<div class="evt-chart-card">' + chartHead(title, sourceLabel, caption ? esc(caption) : "") +
      '<div class="evt-donut-wrap"><div class="evt-donut" role="img" aria-label="' + esc(title + ": " + total + " changes in total. Use the list beside the chart for the breakdown.") +
      '" style="background:conic-gradient(' + stops.join(",") + ')"><div class="evt-donut-center" aria-hidden="true"><b>' + total + "</b><span>total</span></div></div>" +
      '<div class="evt-donut-legend">' + legend + "</div></div></div>";
  }

  function rowMatchesFilter(row, filter) {
    if (filter.kind === "severity") return (row._prio || prioritize(row)) === filter.value;
    if (filter.kind === "enablement") return (row.oracle_enablement || "Not specified by Oracle") === filter.value;
    if (filter.kind === "impact") return (row.oracle_impact || "Not classified by Oracle") === filter.value;
    if (filter.kind === "module") {
      var parts = filter.value.split(": ");
      var pillar = parts[0], mod = parts.slice(1).join(": ");
      return ((row.ui_modules || {})[pillar] || []).indexOf(mod) !== -1;
    }
    return false;
  }

  function renderFilteredList(totalRows, filter) {
    var rows = Object.keys(totalRows).map(function (id) { return totalRows[id]; })
      .filter(function (r) { return rowMatchesFilter(r, filter); });
    var html = '<div class="evt-filter-bar"><span>Showing: <b>' + esc(filter.label) + "</b> \u2014 " + plural(rows.length, "change", "changes") + '</span>' +
      '<button type="button" class="evt-filter-clear" id="evt-clear-filter" data-act="clear-filter">Clear filter</button></div>';
    html += renderCardList("flat", rows, PAGE_FLAT, "h3");
    if (!rows.length) html += '<p class="evt-sub">No changes match this filter.</p>';
    return html;
  }

  // The InfoBeans note for a module: the exact module's note, or the note of the
  // module the data file says is the same product area (its `_aliases` block).
  function relevanceFor(pillar, mod) {
    var rel = state.relevance || {};
    var map = rel[pillar];
    if (!map || typeof map !== "object") return null;
    if (map[mod]) return map[mod];
    var aliases = rel._aliases && rel._aliases[pillar];
    var key = aliases && aliases[mod];
    return key && map[key] ? map[key] : null;
  }

  function renderRelevanceNote(pillar, modules) {
    var industries = state.industries.size ? Array.from(state.industries) : ["Other"];
    var notes = [];
    modules.forEach(function (mod) {
      var byIndustry = relevanceFor(pillar, mod);
      if (!byIndustry) return;
      industries.forEach(function (ind) {
        var text = byIndustry[ind] || byIndustry["Other"];
        if (text) notes.push(text);
      });
    });
    if (!notes.length) return "";
    // De-dupe identical notes (common when several industries share the "Other" fallback)
    var unique = notes.filter(function (t, i) { return notes.indexOf(t) === i; });
    return '<div class="evt-relevance-note"><span class="evt-tag">InfoBeans\u2019 view, not Oracle\u2019s: </span>' +
      esc(unique.join(" ")) + "</div>";
  }

  function badgesFor(row) {
    var badges = "";
    if (row.is_agentic) badges += '<span class="evt-badge evt-badge-ai">AI agent</span>';
    else if (row.is_ai_related) badges += '<span class="evt-badge evt-badge-ai">AI related</span>';
    if (row.is_redwood) badges += '<span class="evt-badge evt-badge-redwood">Redwood</span>';
    if (row.opt_in_ends_26d) badges += '<span class="evt-badge evt-badge-optin">Opt-in closes in 26D</span>';
    if (needsAction(row)) badges += '<span class="evt-badge evt-badge-action">Action may be needed</span>';
    return badges;
  }

  function renderCard(row, level) {
    var h = level || "h4";
    var facts = '<div class="evt-card-meta">' + esc(row.pillars.join(" / ")) + " \u2022 " + esc(row.module) +
      " \u2022 Oracle impact: " + esc(row.oracle_impact) + " \u2022 Enablement: " + esc(row.oracle_enablement) + "</div>";

    var extra = "";
    if (row.impacted_business_processes && row.impacted_business_processes.length) {
      extra += '<div class="evt-card-section-label">Impacted business processes (Oracle)</div>' +
        '<div class="evt-card-meta">' + esc(row.impacted_business_processes.join(", ")) + "</div>";
    }
    if (row.oracle_recommended_actions && row.oracle_recommended_actions.length) {
      extra += '<div class="evt-card-section-label">What we recommend checking</div>' +
        '<ul class="evt-card-list">' + row.oracle_recommended_actions.map(function (a) {
          return "<li>" + esc(a) + "</li>";
        }).join("") + "</ul>";
    }

    return '<article class="evt-card evt-card-clickable" data-act="open-detail" data-id="' + esc(row.id) + '">' +
      '<div class="evt-card-head"><' + h + ' class="evt-card-title">' + esc(row.name) +
      "</" + h + ">" + badgesFor(row) + "</div>" + facts +
      '<div class="evt-card-summary">' + esc(row.summary) + "</div>" + extra +
      '<button type="button" class="evt-card-link" data-act="open-detail" data-id="' + esc(row.id) + '">View full details' +
      '<span class="evt-sr-only"> for ' + esc(row.name) + "</span> \u2192</button></article>";
  }

  // A page of cards with a "Show more" button: the full list stays in memory but only a
  // page is in the DOM, so a visitor who picked everything still gets a fast, short page.
  function renderCardList(key, rows, pageSize, level) {
    lists[key] = rows;
    var limit = state.printAll ? rows.length : Math.min(rows.length, state.shown[key] || pageSize);
    var html = '<div class="evt-card-list-wrap" data-list="' + esc(key) + '" data-page="' + pageSize + '" data-level="' + (level || "h4") + '">' +
      rows.slice(0, limit).map(function (r) { return renderCard(r, level); }).join("") + "</div>";
    html += moreButton(key, rows.length, limit, pageSize);
    return html;
  }

  function moreButton(key, total, shown, pageSize) {
    if (shown >= total) return '<div class="evt-more-wrap" data-more-for="' + esc(key) + '"></div>';
    var left = total - shown;
    return '<div class="evt-more-wrap" data-more-for="' + esc(key) + '">' +
      '<button type="button" class="evt-btn evt-btn-outline evt-btn-sm" data-act="show-more" data-key="' + esc(key) + '">Show ' + Math.min(pageSize, left) + " more</button>" +
      '<button type="button" class="evt-link-btn" data-act="show-all" data-key="' + esc(key) + '">Show all ' + left + " remaining</button>" +
      '<span class="evt-more-note">' + shown + " of " + total + " shown</span></div>";
  }

  function showMore(key, all) {
    var rows = lists[key];
    var wrap = app.querySelector(attrSel("data-list", key));
    var moreWrap = app.querySelector(attrSel("data-more-for", key));
    if (!rows || !wrap || !moreWrap) return;
    var pageSize = parseInt(wrap.getAttribute("data-page"), 10) || PAGE_GROUP;
    var level = wrap.getAttribute("data-level") || "h4";
    var from = state.shown[key] || pageSize;
    var to = all ? rows.length : Math.min(rows.length, from + pageSize);
    state.shown[key] = to;
    wrap.insertAdjacentHTML("beforeend", rows.slice(from, to).map(function (r) { return renderCard(r, level); }).join(""));
    moreWrap.outerHTML = moreButton(key, rows.length, to, pageSize);
    // New cards open where the "Show more" button was, so they are already in view: move
    // focus to the first of them without scrolling (a focus-triggered scroll would be
    // smooth-animated by the site stylesheet and could still be running when the visitor
    // taps a card a moment later).
    var firstNew = wrap.children[from];
    var target = firstNew && firstNew.querySelector(".evt-card-link");
    if (target) { try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); } }
    announce("Showing " + to + " of " + rows.length + " changes.");
  }

  // ── Single-change "sub page" (opened from any card) ─────────────────────
  function listLine(label, arr) {
    return arr && arr.length
      ? '<div class="evt-card-section-label">' + esc(label) + '</div><div class="evt-card-meta">' + esc(arr.join(", ")) + "</div>" : "";
  }

  function renderDetailPage(row) {
    var sev = row._prio || prioritize(row);
    var badges = badgesFor(row) + '<span class="evt-badge evt-badge-prio evt-badge-prio-' + sev.toLowerCase() + '">InfoBeans priority: ' + sev + "</span>";
    var link = safeUrl(row.oracle_url);

    var html = '<button type="button" class="evt-btn evt-btn-outline evt-detail-back" id="evt-back-to-results" data-act="back-results">\u2190 Back to results</button>';
    html += '<article class="evt-detail-page">';
    html += '<h1 class="evt-detail-title" id="evt-heading" tabindex="-1">' + esc(row.name) + "</h1>";
    html += '<div class="evt-badge-row">' + badges + "</div>";
    html += '<div class="evt-card-meta">' + esc(row.pillars.join(" / ")) + " \u2022 " + esc(row.module) +
      " \u2022 Oracle impact: " + esc(row.oracle_impact) + " \u2022 Enablement: " + esc(row.oracle_enablement) + "</div>";
    html += '<div class="evt-card-section-label">Oracle\u2019s summary</div>' +
      '<div class="evt-card-summary">' + esc(row.summary) + "</div>";
    html += listLine("Impacted business processes (Oracle)", row.impacted_business_processes);
    html += listLine("Impacted regions (Oracle)", row.impacted_regions);
    html += listLine("Affected objects (Oracle)", row.affected_objects);
    if (row.oracle_recommended_actions && row.oracle_recommended_actions.length) {
      html += '<div class="evt-card-section-label">What we recommend checking</div>' +
        '<ul class="evt-card-list">' + row.oracle_recommended_actions.map(function (a) {
          return "<li>" + esc(a) + "</li>";
        }).join("") + "</ul>";
    }
    html += link
      ? '<a class="evt-card-link evt-detail-link" href="' + esc(link) + '" target="_blank" rel="noopener">Official Oracle documentation \u2192<span class="evt-sr-only"> (opens in a new tab)</span></a>'
      : '<p class="evt-card-meta">The Oracle documentation link is not available for this change.</p>';
    html += "</article>";
    return html;
  }

  // ── Events (one delegated listener per type: nothing is rebound after a render) ──
  function openDetail(id) {
    saveScrollInHistory();
    state.lastOpenedId = id;
    go(5, { detail: id, keepFilter: true });
  }

  function onClick(e) {
    var target = e.target.closest ? e.target.closest("[data-act]") : null;
    if (!target || !app.contains(target)) return;
    var act = target.getAttribute("data-act");
    switch (act) {
      case "start": go(1); break;
      case "next":
        if (state.step === 3 && !canContinueStep3()) return;
        go(state.step + 1);
        break;
      case "back": go(Math.max(0, state.step - 1)); break;
      case "chip": toggleChip(target); break;
      case "pillar-all": setPillarModules(target.getAttribute("data-pillar"), true); break;
      case "pillar-clear": setPillarModules(target.getAttribute("data-pillar"), false); break;
      case "retry-data":
        loadData(true);
        render({ keepScroll: true, noFocus: true });
        break;
      case "to-closing": go(6); break;
      case "change-selections": state.resultsFilter = null; go(2); break;
      case "start-over": resetAll(); break;
      case "open-detail":
        // A click on the card body opens it, unless the visitor was selecting text.
        if (target.tagName !== "BUTTON" && window.getSelection && String(window.getSelection())) return;
        openDetail(target.getAttribute("data-id"));
        break;
      case "back-results":
        if (window.history.state && window.history.state.detail && window.history.length > 1) { window.history.back(); }
        else go(5);
        break;
      case "filter-results":
        state.resultsFilter = { kind: target.getAttribute("data-kind"), value: target.getAttribute("data-value"), label: target.getAttribute("data-label") };
        state.shown.flat = 0;
        render({ keepScroll: true, noFocus: true });
        var anchor = document.getElementById("evt-detail-anchor");
        scrollToEl(anchor);
        var h = document.getElementById("evt-list-heading");
        if (h) h.focus({ preventScroll: true });
        announce("Showing " + (lists.flat ? lists.flat.length : 0) + " changes: " + state.resultsFilter.label);
        break;
      case "clear-filter":
        state.resultsFilter = null;
        render({ keepScroll: true, noFocus: true });
        scrollToEl(document.getElementById("evt-detail-anchor"));
        break;
      case "toggle-modbar": state.modbarAll = !state.modbarAll; render({ keepScroll: true, noFocus: true }); break;
      case "show-more": showMore(target.getAttribute("data-key"), false); break;
      case "show-all": showMore(target.getAttribute("data-key"), true); break;
      case "share": shareSelection(); break;
      case "print": window.print(); break;
    }
  }

  function onInput(e) {
    var t = e.target;
    if (t.id === "evt-work_email") {
      state.lead.work_email = t.value;
      if (state.fieldErrors.work_email) { delete state.fieldErrors.work_email; setFieldError("work_email", ""); }
      persist();
    } else if (t.hasAttribute && t.hasAttribute("data-module-filter")) {
      applyModuleFilter(t);
    }
  }

  function onChange(e) {
    if (e.target.id === "evt-consent") {
      state.consent = e.target.checked;
      if (state.fieldErrors.consent) { delete state.fieldErrors.consent; setFieldError("consent", ""); }
      persist();
    }
  }

  function onSubmit(e) {
    if (e.target.id === "evt-lead-form") { e.preventDefault(); submitLead(); }
  }

  app.addEventListener("click", onClick);
  app.addEventListener("input", onInput);
  app.addEventListener("change", onChange);
  app.addEventListener("submit", onSubmit);

  // ── Share / print ────────────────────────────────────────────────────────
  function setActionStatus(text) {
    var el = document.getElementById("evt-action-status");
    if (el) el.textContent = text;
  }

  function shareSelection() {
    var url = window.location.origin + window.location.pathname + selectionToHash();
    var text = "Which Oracle Fusion 26D changes matter to us? Start from the same selections:";
    if (window.navigator.share) {
      window.navigator.share({ title: BASE_TITLE, text: text, url: url }).catch(function () { /* cancelled */ });
      return;
    }
    var done = function (ok) { setActionStatus(ok ? "Link copied. Anyone who opens it starts from your selections." : "Could not copy the link. Copy it from here: " + url); };
    if (window.navigator.clipboard && window.navigator.clipboard.writeText) {
      window.navigator.clipboard.writeText(url).then(function () { done(true); }, function () { done(false); });
    } else { done(false); }
  }

  // Printing shows every change, not just the visible page of each list.
  window.addEventListener("beforeprint", function () {
    if (state.step === 5 && !state.printAll) { state.printAll = true; render({ keepScroll: true, noFocus: true }); }
  });
  window.addEventListener("afterprint", function () {
    if (state.printAll) { state.printAll = false; render({ keepScroll: true, noFocus: true }); }
  });

  function resetAll() {
    state.industries = new Set();
    state.pillars = new Set();
    state.modulesByPillar = {};
    state.lead = { work_email: "" };
    state.consent = false;
    state.fieldErrors = {};
    state.submitState = "idle";
    state.submitError = "";
    state.resultsFilter = null;
    state.detailChangeId = null;
    state.shown = {};
    state.modbarAll = false;
    state.sharedNote = "";
    memo.sig = null;
    clearStore();
    go(1);
  }

  // ── Idle reset (VAPT-038) ─────────────────────────────────────────────────
  // On a shared booth device a visitor can walk away mid-journey with their work
  // email typed but not yet submitted; it sits in sessionStorage for the next
  // person. After IDLE_MS without any interaction the journey is cleared
  // (selection, email, consent, saved state) and the welcome step is shown.
  // The clock is a timestamp, not only a timer, so a tablet that slept is
  // cleared as soon as it wakes.
  var IDLE_MS = 3 * 60 * 1000;
  var idle = { last: Date.now(), timer: 0 };
  function hasVisitorState() {
    return state.step > 0 || !!state.lead.work_email || state.consent || state.industries.size > 0 || state.pillars.size > 0;
  }
  function idleReset() {
    state.industries = new Set();
    state.pillars = new Set();
    state.modulesByPillar = {};
    state.lead = { work_email: "" };
    state.consent = false;
    state.fieldErrors = {};
    state.submitState = "idle";
    state.submitError = "";
    state.resultsFilter = null;
    state.detailChangeId = null;
    state.shown = {};
    state.modbarAll = false;
    state.sharedNote = "";
    memo.sig = null;
    clearStore();
    go(0);
    clearStore();   // go() persists the (now empty) snapshot; leave nothing behind
  }
  // Returns true when it cleared the journey. `now` is injectable for tests.
  function idleCheck(now) {
    var t = typeof now === "number" ? now : Date.now();
    if (t - idle.last < IDLE_MS) return false;
    idle.last = t;
    if (!hasVisitorState()) { clearStore(); return false; }
    idleReset();
    return true;
  }
  function idleArm() {
    if (idle.timer) window.clearTimeout(idle.timer);
    idle.timer = window.setTimeout(function () { idleCheck(); idleArm(); }, IDLE_MS + 1000);
  }
  function idleTouch() { idle.last = Date.now(); idleArm(); }
  ["click", "input", "keydown", "touchstart", "scroll"].forEach(function (ev) {
    document.addEventListener(ev, idleTouch, { passive: true, capture: true });
  });
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { idleCheck(); idleArm(); } });
  idleArm();

  // Test hook, inert in production: a test harness sets window.__EVT_TEST__ = {} before this file
  // runs so it can reach the pure helpers without a browser (tests/js/booth_harness.js).
  if (window.__EVT_TEST__) {
    window.__EVT_TEST__.api = {
      idleCheck: idleCheck, idleTouch: idleTouch, IDLE_MS: IDLE_MS, idleLast: function () { return idle.last; },
      state: state, prioritize: prioritize, needsAction: needsAction, safeUrl: safeUrl, esc: esc,
      selectionToHash: selectionToHash, parseSelectionHash: parseSelectionHash, applySelection: applySelection,
      formatApiError: formatApiError, relevanceFor: relevanceFor, modulesWithRows: modulesWithRows,
      canContinueStep3: canContinueStep3, getResults: getResults, renderStep3: renderStep3, renderStep5: renderStep5,
      PILLARS: PILLARS, INDUSTRIES: INDUSTRIES, MODULES_BY_PILLAR: MODULES_BY_PILLAR, VERIFIED_PILLARS: VERIFIED_PILLARS
    };
  }

  // ── Start ────────────────────────────────────────────────────────────────
  function init() {
    try { if ("scrollRestoration" in window.history) window.history.scrollRestoration = "manual"; } catch (e) { /* ignore */ }
    var shared = parseSelectionHash(window.location.hash);
    if (shared) {
      applySelection(shared);
      if (state.pillars.size || state.industries.size) {
        state.sharedNote = "You\u2019re starting from selections a colleague shared: " +
          (state.industries.size ? Array.from(state.industries).join(", ") + " \u00b7 " : "") +
          (state.pillars.size ? Array.from(state.pillars).join(", ") : "no pillars") + ". You can change any of it.";
      }
      clearStore();
      state.step = 0;
    } else {
      restore();
    }
    // The catalogue loads in the background from the first moment, so it is usually
    // ready before the visitor reaches the module step.
    loadData(false);
    replaceHistory();
    render({ noFocus: true, keepScroll: true });
  }

  init();
})();
