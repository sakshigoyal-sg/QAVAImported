/* Oracle AI World 2026 event booth page — "What does Oracle Fusion 26D mean
 * for your business?" Vanilla JS, no framework, no build step (matches the
 * rest of static/marketing/oracle-ai-site/'s hand-written scripts).
 *
 * This file owns three things:
 *   1. The 5-step wizard UI (pure render functions keyed on `state.step`).
 *   2. Fetching the public catalogue/relevance JSON (core/event_catalogue.py
 *      via /api/event/26d-impact/*) and filtering it client-side — no
 *      server round-trip per selection change, so the page stays fast.
 *   3. The real lead-capture POST, with loading/error/success/retry states.
 *
 * The INDUSTRIES/PILLARS/MODULES_BY_PILLAR constants below are the same
 * controlled vocabulary app.py validates server-side (kept in sync by hand —
 * see the comment above the Python copy in app.py's event-booth route block).
 */
(function () {
  "use strict";

  var INDUSTRIES = ["Manufacturing", "Retail and Distribution", "Financial Services",
    "Healthcare", "Professional Services", "Technology", "Other"];

  var PILLARS = ["ERP", "SCM", "HCM", "CX", "EPM", "Platform, AI Agents and Redwood"];

  var VERIFIED_PILLARS = { "ERP": true, "SCM": true, "HCM": true, "Platform, AI Agents and Redwood": true };

  // Mirrors scripts/export_26d_event_catalogue.py's MODULE_MAP exactly — one
  // real Oracle product area per entry, ordered by real 26D frequency (most
  // common first). Kept in sync by hand (see the file header comment).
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
  // release impact review, 70% less testing effort. The closing-step figure is an
  // illustrative estimate built from these and the effort assumptions below.
  var QAVA_REVIEW_REDUCTION = 0.7;
  var QAVA_TEST_REDUCTION = 0.7;
  var EST_HOURS = { triage: 0.5, assess: 4, validate: 3, adopt: 2 };  // per change, illustrative

  var state = {
    step: 0,                // 0 = welcome, 1-5 = wizard, 6 = closing value page
    industries: new Set(),
    pillars: new Set(),
    // modulesByPillar: { "ERP": Set("Financials", ...), ... }
    modulesByPillar: {},
    catalogue: null,
    relevance: null,
    loadError: null,
    lead: { work_email: "" },
    consent: false,
    fieldErrors: {},
    submitState: "idle",    // idle | submitting | error | success
    submitError: "",
    resultsFilter: null,    // { kind: "module"|"enablement"|"impact"|"severity", value, label }
    detailChangeId: null    // set when a single change card is opened full-page
  };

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
    "var(--text-2)", "var(--red)", "var(--border-soft)", "var(--red-soft)"];

  var QAVA_MARK = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" ' +
    'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2l2.3 6.8L21 11l-6.7 2.2L12 20l-2.3-6.8L3 11l6.7-2.2z"/></svg>';

  var app = document.getElementById("evt-app");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // HTML-escape a JSON-stringified value so it survives being embedded inside
  // a double-quoted onclick="..." attribute — the browser decodes entities
  // like &quot; back to " before the handler runs, so the decoded text is
  // valid JS again. Without the esc() wrap, an embedded " would terminate
  // the attribute early and break every inline handler on the page.
  function jsArg(x) { return esc(JSON.stringify(String(x))); }

  // ── Data loading ──────────────────────────────────────────────────────────
  function loadCatalogue() {
    render(); // shows the loading state immediately
    Promise.all([
      fetch("/api/event/26d-impact/catalogue").then(function (r) {
        if (!r.ok) throw new Error("catalogue");
        return r.json();
      }),
      fetch("/api/event/26d-impact/industry-relevance").then(function (r) {
        if (!r.ok) throw new Error("relevance");
        return r.json();
      })
    ]).then(function (results) {
      state.catalogue = results[0];
      state.relevance = results[1];
      state.loadError = null;
      render();
    }).catch(function () {
      state.loadError = "Could not load the 26D release catalogue.";
      render();
    });
  }

  // ── Render dispatch ──────────────────────────────────────────────────────
  function render() {
    if (state.step === 0) {
      app.innerHTML = renderWelcome();
      app.classList.add("evt-wide");
      bindEvents();
      return;
    }
    if (state.loadError) { return renderLoadError(); }
    if (!state.catalogue || !state.relevance) { return renderInitialLoading(); }
    if (state.step === 6 && state.submitState !== "success") state.step = 4;
    var html = "";
    html += renderProgress();
    if (state.step === 1) html += renderStep1();
    else if (state.step === 2) html += renderStep2();
    else if (state.step === 3) html += renderStep3();
    else if (state.step === 4) html += renderStep4();
    else if (state.step === 5) html += renderStep5();
    else html += renderStep6();
    app.innerHTML = html;
    app.classList.toggle("evt-wide", state.step === 5 || state.step === 6);
    bindEvents();
  }

  // ── Welcome ──────────────────────────────────────────────────────────────
  function renderWelcome() {
    function benefit(n, title, body) {
      return '<div class="evt-welcome-benefit"><span class="evt-welcome-num">' + n + "</span>" +
        "<h3>" + esc(title) + "</h3><p>" + esc(body) + "</p></div>";
    }
    var flow = '<div class="evt-flow" aria-hidden="true">' +
      '<span class="evt-flow-node">What changed</span><span class="evt-flow-line"></span>' +
      '<span class="evt-flow-node">What matters to you</span><span class="evt-flow-line"></span>' +
      '<span class="evt-flow-node evt-flow-node-end">What to do next</span></div>';
    return '<div class="evt-welcome">' +
      '<span class="evt-eyebrow">Oracle Fusion 26D</span>' +
      '<h1 class="evt-welcome-h1">Let\u2019s look at what changed, and what matters to you.</h1>' +
      '<p class="evt-welcome-lead">Oracle Fusion keeps evolving. We\u2019ll help you cut through the latest update, ' +
      "focus on the areas your business uses, and see what may be worth reviewing first.</p>" +
      '<p class="evt-welcome-lead">We\u2019ve already brought the published release information. Tell us which parts of Fusion ' +
      "you use, and we\u2019ll show you what changed and how InfoBeans can help you move from release information to action.</p>" +
      flow +
      '<button class="evt-btn evt-welcome-cta" id="evt-start">Show me what changed \u2192</button>' +
      '<div class="evt-welcome-benefits">' +
      benefit("01", "Find what matters to your business", "Narrow the release information to the Fusion pillars and modules your organisation uses.") +
      benefit("02", "Understand what to review first", "Explore relevant changes, published enablement requirements and potential implications for your business processes.") +
      benefit("03", "Spend less time working through the release", "See how InfoBeans can help connect release analysis, impact assessment and focused validation.") +
      "</div></div>";
  }

  function renderInitialLoading() {
    app.innerHTML =
      '<div class="evt-loading"><div class="evt-spinner" aria-hidden="true"></div>' +
      "<p>Loading the 26D release catalogue…</p></div>";
  }

  function renderLoadError() {
    app.innerHTML =
      '<div class="evt-error"><p>' + esc(state.loadError) + "</p>" +
      '<p style="margin:10px 0 18px;">Check your connection and try again.</p>' +
      '<button class="evt-retry-btn" id="evt-retry">Try again</button></div>';
    document.getElementById("evt-retry").addEventListener("click", loadCatalogue);
  }

  function renderProgress() {
    var segs = "";
    for (var i = 1; i <= 6; i++) {
      var cls = i < state.step ? "is-done" : (i === state.step ? "is-active" : "");
      segs += '<div class="evt-progress-seg ' + cls + '"></div>';
    }
    return '<div class="evt-progress" role="progressbar" aria-valuenow="' + state.step +
      '" aria-valuemin="1" aria-valuemax="6">' + segs + "</div>" +
      '<div class="evt-step-label">Step ' + state.step + " of 6 — " + esc(STEP_LABELS[state.step - 1]) + "</div>";
  }

  function chip(label, pressed, onclickAttr) {
    return '<button type="button" class="evt-chip" aria-pressed="' + (pressed ? "true" : "false") +
      '" onclick="' + onclickAttr + '">' +
      '<span class="evt-chip-check"><svg viewBox="0 0 24 24" fill="none" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg></span>' +
      esc(label) + "</button>";
  }

  // ── Step 1: industry ─────────────────────────────────────────────────────
  function renderStep1() {
    var chips = INDUSTRIES.map(function (ind) {
      return chip(ind, state.industries.has(ind), "evtToggleIndustry(" + jsArg(ind) + ")");
    }).join("");
    return (
      '<h1 class="evt-h1">What does Oracle Fusion 26D mean for your business?</h1>' +
      '<p class="evt-sub">Explore the new capabilities and changes most relevant to your Fusion environment. ' +
      "Choose your business areas and modules to build your release impact view.</p>" +
      '<div class="evt-chip-grid" role="group" aria-label="Select one or more industries">' + chips + "</div>" +
      '<div class="evt-nav-row"><button class="evt-btn-outline evt-btn" id="evt-back">Back</button>' +
      '<button class="evt-btn" id="evt-next" ' +
      (state.industries.size ? "" : "disabled") + ">Continue</button></div>"
    );
  }

  // ── Step 2: pillars ──────────────────────────────────────────────────────
  function renderStep2() {
    var chips = PILLARS.map(function (p) {
      var label = p + (VERIFIED_PILLARS[p] ? "" : " (preview)");
      return chip(label, state.pillars.has(p), "evtTogglePillar(" + jsArg(p) + ")");
    }).join("");
    return (
      '<h1 class="evt-h1">Which Fusion pillars do you run?</h1>' +
      '<p class="evt-sub">Select all that apply. CX and EPM are shown for completeness — verified 26D ' +
      "content for those two is still being added.</p>" +
      '<div class="evt-chip-grid" role="group" aria-label="Select one or more Fusion pillars">' + chips + "</div>" +
      navRow(state.pillars.size > 0)
    );
  }

  // ── Step 3: modules ──────────────────────────────────────────────────────
  function renderStep3() {
    var html = '<h1 class="evt-h1">Which modules matter most?</h1>' +
      '<p class="evt-sub">Pick a few — we’ll build your view around these.</p>';
    var pillars = Array.from(state.pillars);
    var anySelected = false;
    pillars.forEach(function (pillar) {
      var mods = MODULES_BY_PILLAR[pillar] || [];
      var sel = state.modulesByPillar[pillar] || new Set();
      if (sel.size) anySelected = true;
      html += '<div class="evt-module-group-label">' + esc(pillar) + "</div>";
      html += '<div class="evt-chip-grid" role="group" aria-label="Select modules for ' + esc(pillar) + '">';
      html += mods.map(function (m) {
        return chip(m, sel.has(m), "evtToggleModule(" + jsArg(pillar) + "," + jsArg(m) + ")");
      }).join("");
      html += "</div>";
    });
    html += navRow(anySelected);
    return html;
  }

  function navRow(canContinue) {
    return '<div class="evt-nav-row"><button class="evt-btn-outline evt-btn" id="evt-back">Back</button>' +
      '<button class="evt-btn" id="evt-next" ' + (canContinue ? "" : "disabled") + ">Continue</button></div>";
  }

  // ── Step 4: lead form ────────────────────────────────────────────────────
  function renderStep4() {
    var l = state.lead;
    var errs = state.fieldErrors;
    function field(key, label, type) {
      return '<div class="evt-form-field ' + (errs[key] ? "has-error" : "") + '">' +
        '<label for="evt-' + key + '">' + esc(label) + "</label>" +
        '<input type="' + type + '" id="evt-' + key + '" value="' + esc(l[key]) + '" ' +
        'aria-invalid="' + (errs[key] ? "true" : "false") + '" />' +
        (errs[key] ? '<div class="evt-field-error">' + esc(errs[key]) + "</div>" : "") + "</div>";
    }
    return (
      '<h1 class="evt-h1">Almost there</h1>' +
      '<p class="evt-sub">We’ll send your personalized 26D summary and relevant follow-up to this address.</p>' +
      field("work_email", "Work email", "email") +
      '<div class="evt-consent-row"><input type="checkbox" id="evt-consent" ' + (state.consent ? "checked" : "") + ' />' +
      '<label for="evt-consent">I agree to receive this summary and relevant follow-up from InfoBeans about Oracle Fusion. ' +
      'See our <a href="privacy.html" target="_blank" rel="noopener">privacy notice</a>.</label></div>' +
      (state.submitState === "error" ? '<div class="evt-field-error" style="margin-bottom:14px;">' + esc(state.submitError) + "</div>" : "") +
      '<div class="evt-nav-row"><button class="evt-btn-outline evt-btn" id="evt-back" ' +
      (state.submitState === "submitting" ? "disabled" : "") + ">Back</button>" +
      '<button class="evt-btn" id="evt-submit" ' + (state.submitState === "submitting" ? "disabled" : "") + ">" +
      (state.submitState === "submitting" ? "Saving…" : "Show my 26D impact view") + "</button></div>"
    );
  }

  // ── Step 5: results ──────────────────────────────────────────────────────
  function matchingRows(pillar, modules) {
    return state.catalogue.changes.filter(function (row) {
      var rowMods = (row.ui_modules || {})[pillar];
      if (!rowMods) return false;
      return rowMods.some(function (m) { return modules.has(m); });
    });
  }

  function computeResults() {
    var groups = [];       // {pillar, modules[], rows[]}
    var totalRows = {};    // id -> row object, deduped across groups
    var aiCount = 0, redwoodCount = 0, optInCount = 0, actionCount = 0;
    var unverifiedPillars = [];

    state.pillars.forEach(function (pillar) {
      var sel = state.modulesByPillar[pillar] || new Set();
      if (!sel.size) return;
      if (!VERIFIED_PILLARS[pillar]) { unverifiedPillars.push(pillar); return; }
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
      groups.push({ pillar: pillar, modules: Array.from(sel), rows: rows });
    });

    return {
      groups: groups, totalRows: totalRows, totalCount: Object.keys(totalRows).length,
      aiCount: aiCount, redwoodCount: redwoodCount, optInCount: optInCount,
      actionCount: actionCount, unverifiedPillars: unverifiedPillars
    };
  }

  function renderStep5() {
    var res = computeResults();
    var groups = res.groups, totalRows = res.totalRows, totalCount = res.totalCount;
    var aiCount = res.aiCount, redwoodCount = res.redwoodCount, optInCount = res.optInCount;
    var unverifiedPillars = res.unverifiedPillars;

    if (state.detailChangeId && totalRows[state.detailChangeId]) {
      return renderDetailPage(totalRows[state.detailChangeId]);
    }

    var insights = computeInsights(groups, totalRows);

    var html = "";
    html += renderHero(totalCount, aiCount, redwoodCount, optInCount, insights.severityCounts);
    html += '<div class="evt-cta-band"><div><h2>Knowing what changed is the start.</h2>' +
      "<p>See what the rest of the work looks like for your selections, and where InfoBeans can help reduce it.</p></div>" +
      '<button class="evt-btn" id="evt-to-closing">See how InfoBeans can help \u2192</button></div>';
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
          "Our assessment, not Oracle's — see the rule under the module chart.") +
        "</div>";
    }

    if (unverifiedPillars.length) {
      html += '<div class="evt-gap-note"><b>' + esc(unverifiedPillars.join(" and ")) + "</b>: we haven't yet " +
        "verified 26D release content for " + (unverifiedPillars.length > 1 ? "these pillars" : "this pillar") +
        ". Ask our team at the booth for a manual briefing, or leave your details and we'll follow up once it's ready.</div>";
    }

    html += '<div id="evt-detail-anchor"></div>';
    if (totalCount) {
      html += '<div class="evt-section-head"><span class="evt-eyebrow">Change by change</span>' +
        "<h2>" + (state.resultsFilter ? "Filtered changes" : "Every relevant change, grouped by module") +
        "</h2></div>";
    }

    if (state.resultsFilter) {
      html += renderFilteredList(totalRows, state.resultsFilter);
    } else {
      groups.forEach(function (g) {
        if (!g.rows.length) return;
        html += '<div class="evt-module-group"><div class="evt-module-group-head">' +
          "<h3>" + esc(g.pillar) + " — " + esc(g.modules.join(", ")) + "</h3>" +
          '<span class="evt-module-group-count">' + g.rows.length + " change" + (g.rows.length === 1 ? "" : "s") + "</span></div>";
        html += renderRelevanceNote(g.pillar, g.modules);
        g.rows.sort(function (a, b) {
          return (b.is_agentic || b.is_redwood ? 1 : 0) - (a.is_agentic || a.is_redwood ? 1 : 0);
        });
        html += g.rows.map(renderCard).join("");
        html += "</div>";
      });
    }

    html += '<div class="evt-nav-row"><button class="evt-btn-outline evt-btn" id="evt-change-selections">Change selections</button>' +
      '<button class="evt-btn-outline evt-btn" id="evt-start-over">Start another search</button></div>';
    return html;
  }

  // ── Step 6: how InfoBeans can save your team time ─────────────────────────
  function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }

  function fmtHours(h) { return (Math.round(h * 10) / 10).toLocaleString("en-US") + " hrs"; }

  function computeEstimate(res) {
    var sev = computeInsights(res.groups, res.totalRows).severityCounts;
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
    var res = computeResults();
    var sev = computeInsights(res.groups, res.totalRows).severityCounts;
    var html = '<div class="evt-hero"><div class="evt-hero-top"><span class="evt-eyebrow evt-eyebrow-on-dark">How InfoBeans can help</span>' +
      '<span class="evt-qava-pill">' + QAVA_MARK + " Powered by QAVA</span></div>" +
      '<h1 class="evt-hero-headline">Knowing what changed is the start. Knowing what to do next is where the time is saved.</h1></div>';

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
      html += '<div class="evt-process" role="list">' +
        [["Review changes", res.totalCount + " to read"],
         ["Assess relevance", hm + " high or medium"],
         ["Identify dependencies", live.length + (live.length === 1 ? " pillar" : " pillars")],
         ["Focus validation", sev.High + " high priority"],
         ["Plan adoption", res.actionCount + " with setup"]
        ].map(function (s, i) {
          return '<div class="evt-process-step" role="listitem"><span class="evt-process-n">' + (i + 1) + "</span><b>" +
            esc(s[0]) + "</b><span>" + esc(s[1]) + "</span></div>";
        }).join("") + "</div>";

      var e = computeEstimate(res);
      html += '<div class="evt-section-head"><span class="evt-eyebrow">Illustrative estimate</span><h2>Your potential time saving</h2></div>' +
        '<div class="evt-est-hero"><div class="evt-est-big"><b>' + esc(Math.round(e.saved).toLocaleString("en-US")) + ' hours</b>' +
        "<span>about " + esc((Math.round(e.saved / 40 * 10) / 10).toLocaleString("en-US")) +
        " person-weeks of effort you could take out of this release with QAVA</span></div>" +
        '<div class="evt-est-roles">' +
        tile(Math.round(e.consult).toLocaleString("en-US") + " hrs", "Consultants: release review and impact assessment") +
        tile(Math.round(e.testing).toLocaleString("en-US") + " hrs", "Testing team: regression planning and validation") +
        tile(Math.round(e.leads).toLocaleString("en-US") + " hrs", "Release leads: setup and adoption decisions") +
        "</div></div>" +
        '<p class="evt-est-method">Illustrative estimate for your ' + res.totalCount + " changes, not a guarantee. It assumes " +
        EST_HOURS.triage * 60 + " minutes to triage each change, " + EST_HOURS.assess + " hours to assess and " + EST_HOURS.validate +
        " hours to plan validation for each high or medium priority change, and " + EST_HOURS.adopt +
        " hours per change needing setup, reduced by the " + Math.round(QAVA_REVIEW_REDUCTION * 100) +
        "% faster impact review and " + Math.round(QAVA_TEST_REDUCTION * 100) +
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
      '<a class="evt-btn evt-btn-link" href="' + esc(QAVA_URL) + '" target="_blank" rel="noopener">Talk to InfoBeans \u2192</a></div>';

    html += '<div class="evt-nav-row"><button class="evt-btn-outline evt-btn" id="evt-back">Back to results</button>' +
      '<button class="evt-btn-outline evt-btn" id="evt-change-selections">Change selections</button></div>';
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
        var sev = prioritize(r);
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
      severityBuckets[prioritize(r)]++;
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
        " may affect your business — " + severityCounts.High + " we'd flag as high priority before go-live.";
    } else {
      headline = totalCount + " Oracle Fusion 26D change" + (totalCount === 1 ? "" : "s") +
        " may affect your business, none flagged as high priority.";
    }
    function stat(n, label) { return '<div class="evt-hero-stat"><b>' + n + "</b><span>" + esc(label) + "</span></div>"; }
    return '<div class="evt-hero">' +
      '<div class="evt-hero-top"><span class="evt-eyebrow evt-eyebrow-on-dark">Your personalized impact view</span>' +
      '<span class="evt-qava-pill">' + QAVA_MARK + " Powered by QAVA</span></div>" +
      '<h1 class="evt-hero-headline">' + esc(headline) + "</h1>" +
      '<div class="evt-hero-stats">' +
      stat(totalCount, "Relevant changes") + '<span class="evt-hero-div"></span>' +
      stat(aiCount, "AI / agent related") + '<span class="evt-hero-div"></span>' +
      stat(redwoodCount, "Redwood changes") + '<span class="evt-hero-div"></span>' +
      stat(optInCount, "Opt-in required") +
      "</div></div>";
  }

  function chartHead(title, sourceLabel, caption) {
    return '<div class="evt-chart-head"><h3>' + esc(title) + "</h3>" +
      '<span class="evt-source-tag evt-source-' + (sourceLabel === "Oracle" ? "oracle" : "infobeans") + '">' +
      esc(sourceLabel) + "</span></div>" +
      (caption ? '<p class="evt-chart-caption">' + caption + "</p>" : "");
  }

  function renderKpiStrip(severityCounts, totalCount) {
    var order = ["High", "Medium", "Low"];
    var tiles = order.map(function (sev) {
      var n = severityCounts[sev];
      var pct = totalCount ? Math.round((n / totalCount) * 100) : 0;
      return '<button type="button" class="evt-kpi-tile evt-kpi-' + sev.toLowerCase() +
        '" onclick="evtFilterResults(' + jsArg("severity") + "," + jsArg(sev) + "," +
        jsArg("InfoBeans priority: " + sev) + ')">' +
        '<div class="evt-kpi-top"><span class="evt-kpi-dot" style="background:' + SEVERITY_COLOR[sev] + '"></span>' +
        "<span>" + sev + "</span></div>" +
        "<b>" + n + "</b>" +
        '<div class="evt-kpi-bar-track"><div class="evt-kpi-bar-fill" style="width:' + pct + "%;background:" +
        SEVERITY_COLOR[sev] + ';"></div></div>' +
        '<span class="evt-kpi-pct">' + pct + "% of your relevant changes</span></button>";
    }).join("");
    return '<div class="evt-chart-head" style="margin-bottom:10px;"><h3>InfoBeans priority</h3></div>' +
      '<p class="evt-chart-caption">Our assessment, not Oracle’s — click a box to see those changes. ' +
      "Based only on fields Oracle itself publishes (impact scale, enablement action, agentic flag, opt-in-closing flag).</p>" +
      '<div class="evt-kpi-row">' + tiles + "</div>";
  }

  // ── Impact by module: stacked bar, colored by InfoBeans priority, click to drill in ──
  function renderModuleBarChart(moduleBuckets) {
    var bars = Object.keys(moduleBuckets).map(function (k) { return moduleBuckets[k]; });
    if (!bars.length) return "";
    bars.sort(function (a, b) { return b.total - a.total; });
    var max = Math.max.apply(null, bars.map(function (b) { return b.total; }));
    var rows = bars.map(function (b) {
      var segs = ["High", "Medium", "Low"].map(function (sev) {
        if (!b[sev]) return "";
        var pct = Math.max(3, Math.round((b[sev] / max) * 100));
        return '<div class="evt-module-bar-seg" style="width:' + pct + "%;background:" + SEVERITY_COLOR[sev] + ';" title="' +
          esc(sev) + ": " + b[sev] + '"></div>';
      }).join("");
      return '<button type="button" class="evt-module-bar-row" onclick="evtFilterResults(' +
        jsArg("module") + "," + jsArg(b.label) + "," + jsArg(b.label) + ')">' +
        '<div class="evt-chart-label">' + esc(b.label) + "</div>" +
        '<div class="evt-module-bar-track">' + segs + "</div>" +
        '<div class="evt-chart-count">' + b.total + "</div></button>";
    }).join("");
    return '<div class="evt-chart-card">' +
      chartHead("Impact by module", "InfoBeans",
        "Click a module to see its changes. Color = InfoBeans priority " +
        '(<span style="color:var(--red)">High</span> / <span style="color:var(--amber)">Medium</span> / ' +
        '<span style="color:var(--green)">Low</span>), not an Oracle rating.') +
      rows + "</div>";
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
      return '<button type="button" class="evt-donut-legend-item" onclick="evtFilterResults(' +
        jsArg(filterKind) + "," + jsArg(e.label) + "," + jsArg(title + ": " + e.label) + ')">' +
        '<span class="evt-donut-dot" style="background:' + color + '"></span>' +
        '<span class="evt-donut-legend-label">' + esc(e.label) + "</span>" +
        '<span class="evt-donut-legend-count">' + e.count + " (" + pctLabel + ")</span></button>";
    }).join("");

    return '<div class="evt-chart-card">' + chartHead(title, sourceLabel, caption ? esc(caption) : "") +
      '<div class="evt-donut-wrap"><div class="evt-donut" style="background:conic-gradient(' +
      stops.join(",") + ')"><div class="evt-donut-center"><b>' + total + "</b><span>total</span></div></div>" +
      '<div class="evt-donut-legend">' + legend + "</div></div></div>";
  }

  function rowMatchesFilter(row, filter) {
    if (filter.kind === "severity") return prioritize(row) === filter.value;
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
    var html = '<div class="evt-filter-bar"><span>Showing: <b>' + esc(filter.label) + "</b> — " + rows.length +
      " change" + (rows.length === 1 ? "" : "s") + '</span>' +
      '<button type="button" class="evt-filter-clear" id="evt-clear-filter">Clear filter</button></div>';
    html += rows.map(renderCard).join("");
    if (!rows.length) html += '<p class="evt-sub">No changes match this filter.</p>';
    return html;
  }

  function renderRelevanceNote(pillar, modules) {
    var map = state.relevance[pillar] || {};
    var industries = state.industries.size ? Array.from(state.industries) : ["Other"];
    var notes = [];
    modules.forEach(function (mod) {
      var byIndustry = map[mod];
      if (!byIndustry) return;
      industries.forEach(function (ind) {
        var text = byIndustry[ind] || byIndustry["Other"];
        if (text) notes.push(text);
      });
    });
    if (!notes.length) return "";
    // De-dupe identical notes (common when several industries share the "Other" fallback)
    var unique = notes.filter(function (t, i) { return notes.indexOf(t) === i; });
    return '<div class="evt-relevance-note"><span class="evt-tag">InfoBeans’ view, not Oracle’s: </span>' +
      esc(unique.join(" ")) + "</div>";
  }

  function renderCard(row) {
    var badges = "";
    if (row.is_agentic) badges += '<span class="evt-badge evt-badge-ai">AI agent</span>';
    else if (row.is_ai_related) badges += '<span class="evt-badge evt-badge-ai">AI related</span>';
    if (row.is_redwood) badges += '<span class="evt-badge evt-badge-redwood">Redwood</span>';
    if (row.opt_in_ends_26d) badges += '<span class="evt-badge evt-badge-optin">Opt-in closes in 26D</span>';
    if (needsAction(row)) badges += '<span class="evt-badge evt-badge-action">Action may be needed</span>';

    var facts = '<div class="evt-card-meta">' + esc(row.pillars.join(" / ")) + " • " + esc(row.module) +
      " • Oracle impact: " + esc(row.oracle_impact) + " • Enablement: " + esc(row.oracle_enablement) + "</div>";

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

    return '<div class="evt-card evt-card-clickable" onclick="evtOpenDetail(' + jsArg(row.id) + ')">' +
      '<div class="evt-card-head"><div class="evt-card-title">' + esc(row.name) +
      "</div>" + badges + "</div>" + facts +
      '<div class="evt-card-summary">' + esc(row.summary) + "</div>" + extra +
      '<span class="evt-card-link">View full details →</span></div>';
  }

  // ── Single-change "sub page" (opened from any card) ─────────────────────
  function renderDetailPage(row) {
    var badges = "";
    if (row.is_agentic) badges += '<span class="evt-badge evt-badge-ai">AI agent</span>';
    else if (row.is_ai_related) badges += '<span class="evt-badge evt-badge-ai">AI related</span>';
    if (row.is_redwood) badges += '<span class="evt-badge evt-badge-redwood">Redwood</span>';
    if (row.opt_in_ends_26d) badges += '<span class="evt-badge evt-badge-optin">Opt-in closes in 26D</span>';
    if (needsAction(row)) badges += '<span class="evt-badge evt-badge-action">Action may be needed</span>';
    var sev = prioritize(row);
    badges += '<span class="evt-badge" style="background:' + SEVERITY_COLOR[sev] +
      ';color:#fff;">InfoBeans priority: ' + sev + "</span>";

    var html = '<button type="button" class="evt-btn-outline evt-btn evt-detail-back" id="evt-back-to-results">' +
      "← Back to results</button>";
    html += '<div class="evt-detail-page">';
    html += '<div class="evt-card-head"><h2 class="evt-detail-title">' + esc(row.name) + "</h2></div>";
    html += '<div class="evt-badge-row">' + badges + "</div>";
    html += '<div class="evt-card-meta">' + esc(row.pillars.join(" / ")) + " • " + esc(row.module) +
      " • Oracle impact: " + esc(row.oracle_impact) + " • Enablement: " + esc(row.oracle_enablement) + "</div>";
    html += '<div class="evt-card-section-label">Oracle’s summary</div>' +
      '<div class="evt-card-summary">' + esc(row.summary) + "</div>";
    if (row.impacted_business_processes && row.impacted_business_processes.length) {
      html += '<div class="evt-card-section-label">Impacted business processes (Oracle)</div>' +
        '<div class="evt-card-meta">' + esc(row.impacted_business_processes.join(", ")) + "</div>";
    }
    if (row.impacted_regions && row.impacted_regions.length) {
      html += '<div class="evt-card-section-label">Impacted regions (Oracle)</div>' +
        '<div class="evt-card-meta">' + esc(row.impacted_regions.join(", ")) + "</div>";
    }
    if (row.affected_objects && row.affected_objects.length) {
      html += '<div class="evt-card-section-label">Affected objects (Oracle)</div>' +
        '<div class="evt-card-meta">' + esc(row.affected_objects.join(", ")) + "</div>";
    }
    if (row.oracle_recommended_actions && row.oracle_recommended_actions.length) {
      html += '<div class="evt-card-section-label">What we recommend checking</div>' +
        '<ul class="evt-card-list">' + row.oracle_recommended_actions.map(function (a) {
          return "<li>" + esc(a) + "</li>";
        }).join("") + "</ul>";
    }
    html += '<a class="evt-card-link evt-detail-link" href="' + esc(row.oracle_url) +
      '" target="_blank" rel="noopener">Official Oracle documentation →</a>';
    html += "</div>";
    return html;
  }

  // ── Event binding ────────────────────────────────────────────────────────
  function bindEvents() {
    var startBtn = document.getElementById("evt-start");
    if (startBtn) startBtn.addEventListener("click", function () { state.step = 1; render(); });
    var toClosing = document.getElementById("evt-to-closing");
    if (toClosing) toClosing.addEventListener("click", function () {
      state.step = 6; state.resultsFilter = null; state.detailChangeId = null; render(); window.scrollTo(0, 0);
    });
    var next = document.getElementById("evt-next");
    if (next) next.addEventListener("click", function () { state.step++; render(); });
    var back = document.getElementById("evt-back");
    if (back) back.addEventListener("click", function () { state.step--; render(); });
    var submit = document.getElementById("evt-submit");
    if (submit) submit.addEventListener("click", onSubmit);
    var changeSel = document.getElementById("evt-change-selections");
    if (changeSel) changeSel.addEventListener("click", function () {
      state.step = 2; state.resultsFilter = null; state.detailChangeId = null; render();
    });
    var startOver = document.getElementById("evt-start-over");
    if (startOver) startOver.addEventListener("click", resetAll);
    var clearFilter = document.getElementById("evt-clear-filter");
    if (clearFilter) clearFilter.addEventListener("click", function () { state.resultsFilter = null; render(); });
    var backToResults = document.getElementById("evt-back-to-results");
    if (backToResults) backToResults.addEventListener("click", function () { state.detailChangeId = null; render(); });

    ["work_email"].forEach(function (key) {
      var el = document.getElementById("evt-" + key);
      if (el) el.addEventListener("input", function () { state.lead[key] = el.value; });
    });
    var consentEl = document.getElementById("evt-consent");
    if (consentEl) consentEl.addEventListener("change", function () { state.consent = consentEl.checked; });
  }

  window.evtToggleIndustry = function (ind) {
    if (state.industries.has(ind)) state.industries.delete(ind); else state.industries.add(ind);
    render();
  };
  window.evtTogglePillar = function (p) {
    if (state.pillars.has(p)) { state.pillars.delete(p); delete state.modulesByPillar[p]; }
    else { state.pillars.add(p); }
    render();
  };
  window.evtFilterResults = function (kind, value, label) {
    state.resultsFilter = { kind: kind, value: value, label: label };
    render();
    var anchor = document.getElementById("evt-detail-anchor");
    if (anchor && anchor.scrollIntoView) anchor.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  window.evtOpenDetail = function (id) {
    state.detailChangeId = id;
    render();
    app.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  window.evtToggleModule = function (pillar, mod) {
    if (!state.modulesByPillar[pillar]) state.modulesByPillar[pillar] = new Set();
    var set = state.modulesByPillar[pillar];
    if (set.has(mod)) set.delete(mod); else set.add(mod);
    render();
  };

  function validateLead() {
    var errs = {};
    var l = state.lead;
    if (!l.work_email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(l.work_email.trim())) {
      errs.work_email = "Enter a valid work email address.";
    }
    state.fieldErrors = errs;
    return Object.keys(errs).length === 0;
  }

  // FastAPI returns `detail` as a plain string for a route's own HTTPException,
  // but as an ARRAY of {msg, loc, ...} objects for a Pydantic validation
  // failure (422) — stringifying that array directly gives "[object
  // Object],[object Object]" instead of a readable message.
  function formatApiError(detail) {
    if (!detail) return "Could not save your details";
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map(function (d) { return d && d.msg ? d.msg : JSON.stringify(d); }).join(" ");
    }
    return "Could not save your details";
  }

  function onSubmit() {
    if (!validateLead()) { render(); return; }
    if (!state.consent) {
      state.submitState = "error";
      state.submitError = "Consent is required before we can show your personalized summary.";
      render();
      return;
    }
    state.submitState = "submitting";
    state.submitError = "";
    render();

    var allModules = new Set();
    Object.keys(state.modulesByPillar).forEach(function (p) {
      state.modulesByPillar[p].forEach(function (m) { allModules.add(m); });
    });
    var shownIds = [];
    state.pillars.forEach(function (p) {
      if (!VERIFIED_PILLARS[p]) return;
      matchingRows(p, state.modulesByPillar[p] || new Set()).forEach(function (r) { shownIds.push(r.id); });
    });

    fetch("/api/event/26d-impact/leads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        work_email: state.lead.work_email.trim(),
        industries: Array.from(state.industries),
        pillars: Array.from(state.pillars),
        modules: Array.from(allModules),
        consent: true,
        shown_change_ids: Array.from(new Set(shownIds)).slice(0, 200)
      })
    }).then(function (r) {
      if (!r.ok) return r.json().then(function (b) { throw new Error(formatApiError(b.detail)); });
      return r.json();
    }).then(function () {
      state.submitState = "success";
      state.step = 5;
      render();
    }).catch(function (err) {
      state.submitState = "error";
      state.submitError = typeof err.message === "string" ? err.message : "Network error — please try again.";
      render();
    });
  }

  function resetAll() {
    state.step = 1;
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
    render();
  }

  loadCatalogue();
})();
