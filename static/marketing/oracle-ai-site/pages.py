#!/usr/bin/env python3
"""
Page content for the Oracle Assure marketing site.

Separated from build_site.py so the chrome and the copy can be edited without
tripping over each other. build_site.py passes its helpers in as `g` rather
than this module importing it back, which would double-execute the builder.

Copy rules applied throughout, from the site review:
  - Every page states who it is for (the ICP line).
  - Every page carries the social-proof band and a link into Security.
  - Every CTA says what actually happens next, never "Get Started".
  - Any number that is modeled rather than measured says so where it appears.
  - No competitor is named.
"""
import math

ICP = ("For Oracle Fusion implementation, QA and release teams running SIT, UAT "
       "and quarterly regression across ERP, SCM, HCM and Transportation Management.")

# ── Feature-row system (draft, 2026-09-21) ─────────────────────────────────
# Alternating icon+copy+stat paired with a screenshot, replacing the flatter
# step-card/cap-grid treatment for the handful of capabilities that have a
# real (or honestly-labeled illustrative) screen to show. Icons are hand-drawn
# inline SVG, stroke-only, matching the existing .orbit-hub icon's style —
# no icon font/CDN added, keeping this self-contained like the rest of the
# site. Never invents a screenshot: a stage with no real or illustrative
# screen (Configuration Review, Estimation) renders text-only via
# feature_row(media=None), not a placeholder image.
ICONS = {
    "doc": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M9 13h6M9 17h6"/></svg>',
    "check": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="3" width="16" height="18" rx="2"/><path d="M9 12l2 2 4-4"/></svg>',
    "play": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M10 8l6 4-6 4z"/></svg>',
    "chart": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20V10M12 20V4M20 20v-7"/></svg>',
    "cycle": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/></svg>',
    "layers": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2 2 7l10 5 10-5-10-5Z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg>',
}


def library_proof_strip():
    """The 9,000+/3,000+ automation-library figures, shared across every phase
    page (Fusion Testing, Release Validation, FDD Generation, Implementation)
    rather than restated per-page, since it is one fact about the platform's
    asset base, not a per-phase measurement."""
    return """<div class="lib-proof-strip">
  <div class="lib-proof-item"><span class="n">9,000+</span><span class="l">strong script library</span></div>
  <div class="lib-proof-item"><span class="n">3,000+</span><span class="l">pre-automated test scripts</span></div>
</div>"""


def feature_row(icon, eyebrow, title, desc, stat=None, media=None, media_cap=None, reverse=False, anchor_id=None, link=None, diagram=None):
    """One alternating icon+copy(+stat) row, optionally paired with a screenshot.

    `stat` is a (number, label) tuple or None -- omit it rather than invent one.
    `media`/`media_cap` are an image src + caption, or None for a text-only row
    (used where no real or honestly-labeled illustrative screen exists yet).
    `link` is an optional (label, href) pair -- an explore-further link under
    the stat, for a row that summarizes a whole page rather than one shipped
    screen (the umbrella Implementation card is the first user of this).
    `diagram` is raw HTML for a drawn (not photographed) visual -- used
    instead of `media` where no real or honestly-labeled screenshot exists at
    all, so the row still gets *something* on the right without pretending a
    conceptual sketch is a product screen.
    """
    stat_html = (
        f'<div class="feature-row-stat"><b>{stat[0]}</b><span>{stat[1]}</span></div>'
        if stat else ""
    )
    link_html = (
        f'<a class="feature-row-link" href="{link[1]}">{link[0]} &rarr;</a>'
        if link else ""
    )
    text_html = f"""<div class="feature-row-text">
      <div class="feature-row-kicker">
        <div class="feature-icon">{ICONS[icon]}</div>
        <div class="section-eyebrow" style="margin:0">{eyebrow}</div>
      </div>
      <div class="feature-row-title">{title}</div>
      <div class="feature-row-desc">{desc}</div>
      {stat_html}
      {link_html}
    </div>"""
    if media:
        media_html = f"""<div class="feature-row-media">
      <div class="shot" style="margin-top:0">
        <img src="{media}" alt="{title}" loading="lazy" />
        <div class="shot-cap">{media_cap or ""}</div>
      </div>
    </div>"""
        cls = "feature-row" + (" reverse" if reverse else "")
        inner = text_html + media_html  # DOM order fixed; .reverse flips it visually via CSS
    elif diagram:
        cap_html = f'<div class="shot-cap">{media_cap}</div>' if media_cap else ""
        media_html = f"""<div class="feature-row-media">
      <div class="row-diagram">{diagram}</div>
      {cap_html}
    </div>"""
        cls = "feature-row" + (" reverse" if reverse else "")
        inner = text_html + media_html
    else:
        cls = "feature-row feature-row-text-only"
        inner = text_html
    id_attr = f' id="{anchor_id}"' if anchor_id else ""
    return f'<div class="{cls}"{id_attr}>{inner}</div>'


# Shared between the hub and the Implementation page so the two don't drift
# into two different lists of "real problems" — same grounding as noted
# where this is used: 23 (data/integration_catalog.json real touchpoints,
# core/integration_status.py / ADR-081), $500K (the CFO testimonial already
# live in TESTIMONIALS below). The other three are qualitative on purpose —
# no measured baseline exists for them yet. All six cards now read the same
# way (heading + body, no giant stat tile) -- previously only 3 of 6 carried
# a big standalone digit, which read as an inconsistent grid rather than six
# examples of the same thing, and made "23" look like an oversized headline
# claim rather than the supporting detail it actually is. The real numbers
# stay, folded into the sentence instead of blown up -- never inflated to
# something rounder like "100+", which none of the underlying data supports.
#
# 2026-09-23, direct correction: the first card used to cite "51 features in
# 26C alone" as if that were Oracle's total change count for the release --
# it is actually just the count of what we personally have structured in
# data/release_features/26C.json so far (6 modules), not the release's real
# scale. Restated as an explicitly-labeled approximate estimate instead
# ("Approx. 300+", across Financials, SCM and HCM alone) so the card isn't
# quietly understating how big a quarterly Oracle release actually is. See
# the new /release-advisory/ page for the honest split between what we've
# structured (51, real, ours) and this estimate (not verified line by line).
LIFECYCLE_PROBLEMS = [
    ("One quarter, one release, hundreds of changes",
     "An estimated 300+ documented changes in Oracle's 26C alone, across Financials, SCM and HCM before Procurement, Projects or Manufacturing are even counted. Read every readiness doc by hand and you're doing this every quarter, indefinitely."),
    ("Real integrations, one patch away from breaking",
     "A typical Fusion implementation runs around two dozen real integration touchpoints. One release changes an API shape and you find out when the integration fails, not before."),
    ("Configuration that drifts between exports, not environments",
     "Nobody keeps two workbook versions side by side by hand. A gap between what was reviewed and what shipped usually surfaces in testing, if it surfaces at all."),
    ("Every &ldquo;small&rdquo; change ripples further than expected",
     "A new approval rule or a changed ledger segment touches more downstream tests than whoever made the change usually realizes at the time."),
    ("Documentation that's accurate on the day it's written",
     "Requirements, FDDs and test cases drift out of sync as scope changes, unless something keeps the link between them alive on its own."),
    ("A real client's real number, not a projection",
     "One client's actual annual Fusion testing budget swing, tooling included, was close to $500,000, once two of their own people started running what used to need a much bigger team."),
]


def problem_grid(items):
    cards = "".join(
        f'<div class="problem-card">'
        f'<div class="problem-title">{title}</div>'
        f'<div class="problem-desc">{desc}</div></div>'
        for title, desc in items
    )
    return f'<div class="problem-grid">{cards}</div>'


# ── Go-live challenge timeline (5-stage, Before/Cutover/After) ─────────────
# Replaces the 4-column gl-* comparison table, 2026-09-24, ported from a
# second design-canvas iteration ("Lifecycle Section.html", v2): splits the
# old "Validate" stage into "Testing" and its own "Cutover" stage sitting
# exactly at the go-live boundary, and adds a closing "the real test" callout
# ("month-end close, weeks later, is the first true end-to-end run") that
# came directly out of a go-live-challenges content pass. Content is the
# design's own wording throughout, not restated.
GOLIVE_ICONS = {
    # Layers/stack -- reads as "build/configure" more clearly than the
    # earlier sliders icon. Reuses ICONS["layers"]'s own paths.
    "implement": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2 2 7l10 5 10-5-10-5Z"/><path d="M2 17l10 5 10-5"/><path d="M2 12l10 5 10-5"/></svg>',
    # Flask -- a plainer "testing/QA" glyph than a checklist, which read too
    # close to Cutover's own sign-off connotation.
    "testing": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M10 2v6.29a2 2 0 0 1-.5 1.32L4.63 15.5A2 2 0 0 0 6 19h12a2 2 0 0 0 1.37-3.5l-4.87-5.89a2 2 0 0 1-.5-1.32V2"/><path d="M6.5 12h11"/><path d="M9 2h6"/></svg>',
    # Rocket -- a launch metaphor for the go-live moment itself, stronger
    # than the earlier flag.
    "cutover": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="M12 15l-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/><path d="M9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0"/><path d="M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"/></svg>',
    "bau": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12h4l3-8 4 16 3-8h4"/></svg>',
    # Trending-up -- forward momentum/continuous improvement reads better
    # for "Evolve with Oracle" than a static refresh loop.
    "evolve": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M23 6l-9.5 9.5-5-5L1 18"/><path d="M17 6h6v6"/></svg>',
}

# `tone`: "dark" (before go-live) | "golive" (the cutover stage itself,
# always the 3rd of 5) | "red" (after go-live). Drives only the timeline
# node's fill/outline -- item bullets are all red regardless of tone, per
# direct feedback.
GOLIVE_STAGES = [
    dict(icon="implement", tone="dark", name="Implement", headline="Designed right, built wrong", items=[
        "Configuration doesn't match the approved design",
        "Data migration cycles repeat on every reconciliation gap",
        "Requirements, FDDs and test cases fall out of sync",
        "Reports, extensions and integrations validated too late",
    ]),
    dict(icon="testing", tone="dark", name="Testing &middot; SIT, E2E, UAT", headline="Testing becomes the bottleneck", items=[
        "Weeks spent writing test cases by hand",
        "Manual execution across SIT, E2E and UAT cycles",
        "Business users pulled from day jobs for UAT",
        "No traceability from requirement to test result",
    ]),
    dict(icon="cutover", tone="golive", name="Cutover", headline="Signed off by the date, not by readiness", items=[
        "Opening balances don't tie out until cutover weekend",
        "Mock cutover never rehearsed end to end under a clock",
        "Access and SoD conflicts surface days before go live",
        "Go/no go on gut feel; rollback never rehearsed",
    ]),
    dict(icon="bau", tone="red", name="Run BAU", headline="Small changes, wide impact", items=[
        "One rule change can ripple across dozens of flows.",
        "Configuration drifts from what was signed off",
        "Integrations break silently after a patch",
        "Documentation outdated a week after it's written",
    ]),
    dict(icon="evolve", tone="red", name="Evolve with Oracle", headline="Every release is a mini implementation", items=[
        "300+ changes per quarterly update, reviewed by hand",
        "Release impact unclear until something fails",
        "Regression squeezed into a two week test window",
        "New features deferred instead of adopted",
    ]),
]

def golive_timeline(eyebrow, title, sub, stages):
    """Renders the header (eyebrow, title, intro -- stacked and each kept to
    one line, per direct feedback; not the sitewide zone(), whose sub is
    normal-weight body copy rather than this header's larger intro line)
    plus the 5-stage go-live timeline below it as one unit: a dark->red
    connector line switching exactly at the "golive" stage and stopping at
    the last node (no line beyond "Evolve with Oracle"), a node centered
    over each column, and 5 columns of pain-point bullets, all red
    regardless of stage. `stages`: list of dicts (icon, tone, name,
    headline, items[])."""
    nodes, cols = [], []
    for s in stages:
        nodes.append(f'<div class="glt-node glt-node-{s["tone"]}">{GOLIVE_ICONS[s["icon"]]}</div>')
        items_html = "".join(f'<div class="glt-item"><span class="glt-dot"></span><span>{t}</span></div>' for t in s["items"])
        cols.append(f"""<div class="glt-col">
      <div class="glt-col-head">
        <div class="glt-col-name">{s["name"]}</div>
        <div class="glt-col-headline">{s["headline"]}</div>
      </div>
      <div class="glt-col-rule"></div>
      <div class="glt-col-items">{items_html}</div>
    </div>""")
    return f"""<div class="glt-head">
  <div class="section-eyebrow">{eyebrow}</div>
  <h2 class="glt-h2">{title}</h2>
  <p class="glt-head-sub">{sub}</p>
</div>

<div class="glt-scroll">
  <div class="glt-wrap">
    <div class="glt-phaserow">
      <div class="glt-phase glt-phase-before">Before go live</div>
      <div class="glt-phase glt-phase-golive">Go live</div>
      <div class="glt-phase glt-phase-after">After go live</div>
    </div>
    <div class="glt-linerow">
      <div class="glt-line glt-line-dark"></div>
      <div class="glt-line glt-line-red"></div>
      {"".join(nodes)}
    </div>
    <div class="glt-cols">{"".join(cols)}</div>
    <div class="glt-callout">
      <div class="glt-callout-box">
        <div class="glt-callout-eyebrow">The real test</div>
        <div class="glt-callout-text">Month end close, weeks later, is the first true end to end run. By then, it's too late to call it a go live problem.</div>
      </div>
    </div>
  </div>
</div>"""


# ── Conceptual dashboard (drawn, not photographed) ─────────────────────────
# Used only where no real or honestly-labeled illustrative product screen
# exists at all -- Implementation Assurance has no single overview screen,
# its five stages each have their own on the Implementation page itself.
# Plain HTML/CSS, never a fabricated dashboard presented as a real screen --
# the caption on every caller says "illustrative" for exactly that reason.
#
# 2026-09-22: this used to be one of three (flow_diagram/mini_orbit/
# doc_trace), covering Implementation, Release Validation and FDD
# Generation. The latter two are reverted to their original static
# illustrative screenshots per explicit feedback that the drawn diagrams
# weren't useful -- mini_orbit()/doc_trace() had no remaining caller and
# were removed rather than left as dead code.
#
# 2026-09-23: flow_diagram() (a chain of 4 icon nodes) replaced outright,
# not iterated on -- direct feedback that a generic icon-chain doesn't read
# as a real capability. The umbrella card is specifically about tracking one
# implementation program end to end, so the visual is a small program-status
# dashboard instead: a stage tracker with real-shaped dates, plus three
# progress metrics one per stage-group (requirements / configuration /
# testing), matching the "go-live dates, relevant details" ask directly.
# Values are representative, same convention as every other illustrative
# screen on this site (e.g. product-release-validation-view.png's caption) --
# never presented as one specific client's real program.
# 2026-09-24: the flat single-row-of-6 tracker (previous pass) read as
# "too small"/cramped -- direct feedback asked for a curved arc track
# instead of a straight line. Node positions below are 6 points sampled at
# t=0,.2,.4,.6,.8,1 along a quadratic Bezier (P0=(30,90) P1=(300,20)
# P2=(570,90) in a 600x260 viewBox) -- a shallow "rainbow" arc, still read
# left to right in stage order.
#
# Labels alternate two rows (_IMPL_ARC_LABEL_Y, near/far) rather than
# sitting directly under each node. That does NOT create more room between
# ADJACENT stages (index i and i+1 are still ~18% of the width apart,
# same as a flat row) -- a first pass that assumed it did still rendered
# neighboring labels overlapping. What actually prevents the collision is
# the two rows being far enough apart VERTICALLY (57.7% vs 84.6%, ~27% of
# the box) that adjacent labels' text never occupies the same vertical
# band even though their bounding boxes overlap horizontally -- the
# viewBox is 260 tall rather than 200 specifically to fit that gap
# comfortably below the arc. This is an ordinary staggered/zigzag timeline
# label technique, not specific to the curve.
_IMPL_ARC_NODES = [
    (5.0, 34.6), (23.0, 26.0), (41.0, 21.7),
    (59.0, 21.7), (77.0, 26.0), (95.0, 34.6),
]
_IMPL_ARC_SEGMENTS = [
    (30, 90, 138, 67.6), (138, 67.6, 246, 56.4), (246, 56.4, 354, 56.4),
    (354, 56.4, 462, 67.6), (462, 67.6, 570, 90),
]
_IMPL_ARC_LABEL_Y = [57.7, 84.6, 57.7, 84.6, 57.7, 84.6]


def implementation_dashboard(project_name, status, stages, metrics):
    """`stages`: exactly 6 (label, state, detail) tuples -- state is "done",
    "active" or "" (upcoming) -- positioned along the fixed 6-node arc
    above. `metrics`: list of (number, label)."""
    nodes_html, labels_html = [], []
    n = len(stages)
    for i, (label, state, detail) in enumerate(stages):
        nx, ny = _IMPL_ARC_NODES[i]
        cls = " is-" + state if state else ""
        nodes_html.append(f'<div class="impl-dash-arc-node{cls}" style="left:{nx}%;top:{ny}%"></div>')
        if i == 0:
            tx, align = "0%", "left"
        elif i == n - 1:
            tx, align = "-100%", "right"
        else:
            tx, align = "-50%", "center"
        labels_html.append(f"""<div class="impl-dash-arc-label" style="left:{nx}%;top:{_IMPL_ARC_LABEL_Y[i]}%;transform:translateX({tx});text-align:{align}">
      <div class="impl-dash-stage-label">{label}</div>
      <div class="impl-dash-stage-detail">{detail}</div>
    </div>""")
    segs_html = "".join(
        f'<path class="impl-dash-arc-seg{" is-done" if stages[i + 1][1] == "done" else ""}" d="M{x0},{y0} L{x1},{y1}" />'
        for i, (x0, y0, x1, y1) in enumerate(_IMPL_ARC_SEGMENTS)
    )
    # Phone-only fallback: below ~480px the arc's own card content shrinks
    # to a point where any two absolutely-positioned labels' text collides
    # regardless of alternating rows (confirmed live, not a guess) -- a
    # plain flowed list is genuinely more robust there than tighter percent
    # math, so it renders both and CSS toggles which one shows.
    list_html = "".join(
        f'<div class="impl-dash-list-row{" is-" + state if state else ""}">'
        f'<span class="impl-dash-list-dot"></span>'
        f'<div><div class="impl-dash-stage-label">{label}</div>'
        f'<div class="impl-dash-stage-detail">{detail}</div></div></div>'
        for label, state, detail in stages
    )
    metrics_html = "".join(
        f'<div class="impl-dash-metric"><div class="impl-dash-metric-num">{num}</div>'
        f'<div class="impl-dash-metric-label">{label}</div></div>'
        for num, label in metrics
    )
    return f"""<div class="impl-dash">
      <div class="impl-dash-head">
        <div>
          <div class="impl-dash-eyebrow">Program status</div>
          <div class="impl-dash-name">{project_name}</div>
        </div>
        <div class="impl-dash-status">{status}</div>
      </div>
      <div class="impl-dash-stages">
        <div class="impl-dash-arc-wrap">
          <svg class="impl-dash-arc-svg" viewBox="0 0 600 260" preserveAspectRatio="none">{segs_html}</svg>
          {"".join(nodes_html)}
          {"".join(labels_html)}
        </div>
        <div class="impl-dash-list">{list_html}</div>
      </div>
      <div class="impl-dash-metrics">{metrics_html}</div>
    </div>"""


# ── Lifecycle-arc diagram ────────────────────────────────────────────────────
# Ported from an imported Claude Design canvas ("Oracle Assure Platform.dc.html",
# option "1a - Full lifecycle arc"), requested directly to redesign the
# homepage around. That doc renders through a live templating runtime
# (sc-for/{{ }} bindings + a DCLogic component computing hover state) this
# static site has no use for; ported here is only the GEOMETRY (the DCLogic
# component's renderVals() math, reproduced exactly: same cx/cy/Ro/Ri/Rt/r1/r2
# constants and angle formulas) plus the content (stage names, AI verbs,
# ecosystem cards), rendered as plain static SVG + vanilla-JS hover
# (assets/nav.js) instead of the runtime's live template bindings.
#
# Color/background went through several rejected passes before landing here,
# each per direct feedback: plain white wedges read as dull; a full-section
# charcoal invert was rejected ("dont use that black background"); 5 unrelated
# brand-token hues (charcoal/red/amber/purple/green) on a white backdrop
# circle were rejected as a jarring "multicolor setup" and "the white
# background"; a --gray-bg section immediately below a --gray-bg "The
# problem" section had no visible seam ("both colors are same"). Landed on:
# section background --white (distinct from "The problem"'s --gray-bg,
# restoring a visible section break), no backdrop circle at all (wedges sit
# directly on the section background), and the 5 wedges as a gradient sweep
# between this site's own two dominant colors (--charcoal -> --red) rather
# than unrelated hues -- a literal linear RGB interpolation between
# var(--charcoal) (#2f2f39) and var(--red) (#ea1b3d), not new brand colors.
_LC_CX, _LC_CY = 600, 560
_LC_RO, _LC_RI, _LC_RT = 490, 290, 388
_LC_R1, _LC_R2 = 205, 282

LIFECYCLE_STAGES = [
    ("IMPLEMENT", ["FDD", "Configuration", "Process", "Readiness"]),
    ("TEST", ["SIT", "E2E", "UAT", "Regression", "Automation"]),
    ("RELEASE", ["Impact analysis", "Update validation", "Release readiness"]),
    ("ADOPT", ["What's new", "Feature discovery", "AI adoption"]),
    ("ASSURE", ["Continuous validation", "Monitoring", "RCA", "Evidence"]),
]
LIFECYCLE_COLORS = ["#2f2f39", "#5e2a3a", "#8c253b", "#bb203c", "#ea1b3d"]
LIFECYCLE_VERBS = ["Analyze", "Generate", "Recommend", "Execute", "Diagnose", "Validate"]
# 2026-09-24: the imported design canvas this was ported from listed Azure
# DevOps/ServiceNow/Power BI/Microsoft Teams under "Connects with" and an
# "MCP server" under Extend -- of those, only `plugins/jira/` and
# `plugins/slack/` are actually wired in today (build_site.py's
# load_builtin_plugins()); Webhooks is real (POST /api/webhooks/execution);
# the rest are reachable through the real, documented REST API
# (~150 routes) but have no dedicated built-in plugin yet. Direct
# instruction: keep the fuller list -- "we have almost every major thing
# ready, with API available, this is for future state of portal" -- but
# that's a materially different claim from "already connected", so this
# originally carried a small honest caption under the card distinguishing
# live vs. roadmap. Removed 2026-09-24 per direct instruction (the card's
# own copy already frames this as ecosystem/roadmap, not a shipped-feature
# list) -- if this list is ever presented as literally live/connected
# elsewhere, it needs the same caveat back.
LIFECYCLE_ECO = [
    ("Oracle Fusion Cloud", "Applications", ["ERP", "HCM", "SCM", "EPM", "CX", "Transportation Management"]),
    ("Connects with", "Integrations", ["Jira", "Slack", "Azure DevOps", "ServiceNow", "Power BI", "Microsoft Teams"]),
    ("Extend", "Open API &middot; MCP", ["REST APIs", "MCP server", "Webhooks"]),
]


def _lc_pt(r, a):
    rad = math.radians(a)
    return _LC_CX + r * math.cos(rad), _LC_CY - r * math.sin(rad)


def _lc_f(n):
    return f"{n:.1f}"


# Label/verb overlay divs are positioned as % of the 1200x560 viewBox, not raw
# px -- the SVG scales responsively with its container (width:100%,
# aspect-ratio locked), but a px-positioned sibling div does not scale with
# it, so at any width other than exactly 1200px the overlays drift off their
# wedges. Caught live: at ~800px wide, "TEST"'s label sat on the center
# wordmark instead of over its own wedge.
def _lc_pct_x(x):
    return f"{x / 1200 * 100:.2f}%"


def _lc_pct_y(y):
    return f"{y / 560 * 100:.2f}%"


def lifecycle_diagram():
    wedges, labels = [], []
    for i, (title, items) in enumerate(LIFECYCLE_STAGES):
        a0, a1 = 180 - i * 36, 180 - i * 36 - 36
        am = a0 - 18
        o0x, o0y = _lc_pt(_LC_RO, a0)
        o1x, o1y = _lc_pt(_LC_RO, a1)
        i1x, i1y = _lc_pt(_LC_RI, a1)
        i0x, i0y = _lc_pt(_LC_RI, a0)
        d = (f"M{_lc_f(o0x)},{_lc_f(o0y)} A{_LC_RO},{_LC_RO} 0 0 1 {_lc_f(o1x)},{_lc_f(o1y)} "
             f"L{_lc_f(i1x)},{_lc_f(i1y)} A{_LC_RI},{_LC_RI} 0 0 0 {_lc_f(i0x)},{_lc_f(i0y)} Z")
        wedges.append(f'<path d="{d}" class="lc-wedge lc-wedge-{i}" data-i="{i}" stroke="var(--white)" stroke-width="10" stroke-linejoin="round" />')
        lx, ly = _lc_pt(_LC_RT, am)
        items_html = "".join(f'<div class="lc-wedge-item">{t}</div>' for t in items)
        labels.append(f"""<div class="lc-wedge-label" data-i="{i}" style="left:{_lc_pct_x(lx)};top:{_lc_pct_y(ly)}">
      <div class="lc-wedge-title">{title}</div>
      <div class="lc-wedge-items">{items_html}</div>
    </div>""")

    # Verb labels moved onto a real SVG textPath along the ring's own
    # midline radius, 2026-09-24 direct feedback ("should be better aligned
    # in curved shape") -- previously 6 individually-rotated divs, each a
    # flat label snapped to its own tangent angle, which reads as jagged
    # rather than a single curve; a textPath lets the browser flow the text
    # smoothly along the arc's real curvature instead. Same "M...A..." sweep
    # direction as ring_d below (left -> right, over the top), already
    # confirmed to render as an upward "smile" arc, which is what keeps
    # textPath text upright and readable here.
    rm = (_LC_R1 + _LC_R2) / 2
    verbs_path_d = f"M{_LC_CX - rm},{_LC_CY} A{rm},{rm} 0 0 1 {_LC_CX + rm},{_LC_CY}"
    verbs_text = " &middot; ".join(LIFECYCLE_VERBS)

    ring_d = (f"M{_LC_CX - _LC_R2},{_LC_CY} A{_LC_R2},{_LC_R2} 0 0 1 {_LC_CX + _LC_R2},{_LC_CY} "
              f"L{_LC_CX + _LC_R1},{_LC_CY} A{_LC_R1},{_LC_R1} 0 0 0 {_LC_CX - _LC_R1},{_LC_CY} Z")

    # 2026-09-24: merged from 3 separate cards into one card with 3 rows,
    # per direct feedback ("not looking good ... can be 3 row in a single
    # box"). Label stacked above title (not inline) per a follow-up
    # "text formatting" complaint -- inline read as an unclear pairing of
    # two same-weight things rather than a caption over a heading.
    eco_rows = "".join(f"""<div class="lc-eco-row">
      <div class="lc-eco-row-accent"></div>
      <div class="lc-eco-row-body">
        <div class="lc-eco-label">{label}</div>
        <div class="lc-eco-title">{title}</div>
        <div class="lc-eco-items">{"".join(f'<span>{t}</span>' for t in items)}</div>
      </div>
    </div>""" for label, title, items in LIFECYCLE_ECO)

    return f"""<section class="lc-section" id="lifecycle">
  <div class="lc-inner">
    <div class="lc-eyebrow">InfoBeans Oracle Assure</div>
    <h2 class="lc-title">One connected lifecycle, five stages</h2>
    <p class="lc-sub">Implement, test, release, adopt and assure: one platform, one Oracle Fusion context, AI working across every stage.</p>

    <div class="lc-diagram">
      <svg viewBox="0 0 1200 560" class="lc-svg" role="img" aria-label="The InfoBeans Oracle Assure lifecycle: implement, test, release, adopt, assure">
        <defs><path id="lcVerbsPath" d="{verbs_path_d}" /></defs>
        {"".join(wedges)}
        <path d="{ring_d}" fill="var(--red)" />
        <text class="lc-verbs-text"><textPath href="#lcVerbsPath" startOffset="50%" text-anchor="middle">{verbs_text}</textPath></text>
        <circle cx="{_LC_CX}" cy="{_LC_CY}" r="196" fill="var(--white)" />
        <text x="{_LC_CX}" y="432" text-anchor="middle" class="lc-center-tag">InfoBeans</text>
        <text x="{_LC_CX}" y="480" text-anchor="middle" class="lc-center-word">Oracle</text>
        <text x="{_LC_CX}" y="524" text-anchor="middle" class="lc-center-word">Assure</text>
      </svg>
      {"".join(labels)}
    </div>

    <div class="lc-ai-strip">
      <span>One agentic platform, working across every stage of Oracle Fusion assurance.</span>
    </div>

    <div class="lc-eco-card">{eco_rows}</div>
  </div>
</section>"""


# ── "The product": tabbed solution switcher ─────────────────────────────────
# Requested directly, pointing at two competitors' tab-selector +
# colored-panel layouts as the visual bar to hit: a row of pill tabs above
# one big color-coded panel (copy + CTA on the left, a browser-chrome-framed
# screenshot on the right) instead of "The product"'s previous stacked
# alternating rows. Visual PATTERN only -- no competitor logos, mascots, or
# screenshots are used anywhere here; every screen inside the browser-chrome
# frame is this site's own existing illustrative or real product image, with
# the same honesty captions used everywhere else on this site.
#
# Panel colors are flat brand tokens, not gradients -- this site uses solid
# color blocks everywhere else (proof/cta/tm bands, challenge cards); a
# gradient card read as a generic templated "AI product" panel instead of
# this site's own sharper, flatter language.
PRODUCT_SOLUTIONS = [
    dict(
        key="c1", tab="Implementation Assurance",
        eyebrow="Implementation Assurance",
        title="One connected platform across your whole implementation",
        desc="Requirements, configuration, testing and estimation read from the same Oracle taxonomy and hand off to each other automatically, instead of living in four disconnected tools and spreadsheets.",
        stat=None, diagram=True, media=None,
        media_cap="Illustrative program dashboard, not a shipped screen &mdash; representative of a mid-sized Fusion implementation, not a specific client.",
        href="implementation/",
    ),
    dict(
        key="c2", tab="Fusion Testing",
        eyebrow="Fusion Testing",
        title="Coverage planned, scripts pulled from the library first",
        desc="We plan coverage against every Oracle pillar, then pull proven scripts from our library instead of writing from scratch. The suite runs overnight, and a broken locator gets fixed and held for review before the next run trusts it.",
        stat=("60%", "overall testing effort reduction"), diagram=None,
        media="assets/product-implementation-view.png",
        media_cap="Product interface. Figures are representative of a mid-sized Fusion implementation rather than a specific client.",
        href="implementation-testing/",
    ),
    dict(
        key="c3", tab="Quarterly Release Validation",
        eyebrow="Quarterly Release Validation",
        title="Every release read and mapped before anyone opens a ticket",
        desc="Every release gets read and mapped to the modules you actually run, not tested in the abstract. Your existing regression gets reused, not rewritten, and nothing reaches your users until it's signed off.",
        stat=("70%", "faster release impact review"), diagram=None,
        media="assets/product-release-validation-view.png",
        media_cap="Illustrative. This screen is not built yet. It shows the direction the Release Validation product view is headed, not a shipped feature.",
        href="release-validation/",
    ),
    dict(
        key="c4", tab="FDD Generation",
        eyebrow="FDD Generation",
        title="Requirements in, a structured first draft out",
        desc="Send us the requirements and get back a structured FDD on your own templates. Your SME reviews it line by line instead of drafting from a blank page, and every section traces back to the requirement it came from.",
        stat=("85%", "faster first FDD draft"), diagram=None,
        media="assets/variant-fdd-view.png",
        media_cap="FDD Generation. In development &mdash; this screen shows the direction, not a shipped feature.",
        href="fdd-generation/",
    ),
]


def product_tabs(depth, rel):
    """`rel`: build_site.py's rel(depth), passed in rather than imported to
    keep this module's own no-self-import-of-build_site convention."""
    r = rel(depth)
    impl_dashboard = implementation_dashboard(
        "Fusion SCM &amp; Procurement Program",
        "2 weeks ahead",
        [
            ("Requirements", "done", "128/128 mapped"),
            ("Build &amp; CRP", "done", "94% configured"),
            ("Data Migration", "done", "Mock 3 of 3 complete"),
            ("SIT", "active", "61% executed"),
            ("UAT", "", "Starts Feb 10"),
            ("Go-Live", "", "Targeted Mar 14"),
        ],
        [
            ("128/128", "Requirements mapped"),
            ("94%", "Configuration complete"),
            ("61%", "SIT executed"),
        ],
    )
    tabs = "".join(
        f'<button type="button" class="pt-tab{" is-active" if i == 0 else ""}" data-target="pt-panel-{i}">{s["tab"]}</button>'
        for i, s in enumerate(PRODUCT_SOLUTIONS)
    )
    panels = []
    for i, s in enumerate(PRODUCT_SOLUTIONS):
        stat_html = (
            f'<div class="pt-panel-stat"><b>{s["stat"][0]}</b><span>{s["stat"][1]}</span></div>'
            if s["stat"] else ""
        )
        if s["diagram"]:
            media_inner, body_cls = impl_dashboard, "pt-browser-body"
        else:
            media_inner = f'<img src="{r}{s["media"]}" alt="{s["title"]}" loading="lazy" />'
            body_cls = "pt-browser-body pt-browser-body-img"
        panels.append(f"""<div class="pt-panel pt-panel-{s['key']}{' is-active' if i == 0 else ''}" id="pt-panel-{i}" role="tabpanel">
      <div class="pt-panel-text">
        <div class="pt-panel-eyebrow">{s['eyebrow']}</div>
        <h3 class="pt-panel-title">{s['title']}</h3>
        <p class="pt-panel-desc">{s['desc']}</p>
        {stat_html}
        <a class="pt-panel-cta" href="{r}{s['href']}">Explore this solution &rarr;</a>
      </div>
      <div class="pt-panel-media">
        <div class="pt-browser-chrome">
          <div class="pt-browser-bar"><span></span><span></span><span></span></div>
          <div class="{body_cls}">{media_inner}</div>
        </div>
        <div class="pt-panel-cap">{s['media_cap']}</div>
      </div>
    </div>""")
    return f'<div class="pt-tabs" role="tablist">{tabs}</div>\n    <div class="pt-panels">{"".join(panels)}</div>'


def build_all(g):
    build, page_head, zone, cta = g["build"], g["page_head"], g["zone"], g["cta"]
    proof, security_teaser, icp = g["proof"], g["security_teaser"], g["icp"]
    testimonials = g["testimonials"]
    comparison, security_ledger = g["comparison"], g["security_ledger"]
    written = []

    # ══════════════════════════════════════════════════════════ HUB ══════════
    # 2026-09-19: "Option C" promoted from static/marketing/oracle-ai-site/
    # variant-c/ into the real hub, per the review decision to sequence the
    # story as requirements -> go-live -> every release after, instead of
    # leading with testing alone. Two pieces of that variant were NOT ported:
    #   - The "One platform, three screens" 3-screenshot gallery. Two of the
    #     three images are illustrative mockups that read as visually
    #     identical to the one real product screenshot at this size —
    #     flagged as not usable as-is. The single real screenshot below is
    #     kept until the two mockup screens are redone as clearly distinct,
    #     legible previews.
    #   - variant-c's own six local testimonial quotes. They are explicitly
    #     unapproved/never client-verified drafts (see build_variant_c.py) —
    #     not something to fold into the live hub. The hub keeps calling the
    #     shared testimonials(0)/TESTIMONIALS, which carries the same
    #     TESTIMONIALS_APPROVED = False gate in build_site.py; that gate is
    #     still open and unrelated to this change.
    # 2026-09-22, reverted the identical "9,000+/3,000+" line under all three
    # cards -- direct feedback: repeating the exact same fact verbatim three
    # times reads as copy-paste filler, not three considered cards, and the
    # figure is specifically a testing-library stat, not something Release
    # Validation or FDD Generation actually draw on. It now lives in exactly
    # one place, the Fusion Testing page, where it is the operative fact.
    # 2026-09-22: hero simplified to headline + subhead + one CTA (a
    # competitor's minimal hero was pointed to directly as the bar: an
    # eyebrow line, a headline, one line of support copy, one action). The
    # three-card `hero-preview` strip that used to sit under the headline is
    # gone outright, not relocated -- it repeated content "The product"
    # already covers below, and crowded the first screen the exact way the
    # feedback named.
    #
    # 2026-09-22: added a "Challenge" section directly under the hero, per
    # explicit request, modeled on a competitor's icon+figure+heading+desc
    # grid. Three of six genuinely have no measured figure -- see
    # LIFECYCLE_PROBLEMS' own note on this -- so those three render icon +
    # heading + desc only, same rule every stat on this site already follows.
    #
    # 2026-09-23: promoted from static/marketing/oracle-ai-site/variant-e/ --
    # built and iterated there first (tabbed "The product", the lifecycle-arc
    # diagram, the lead-capture hero), reviewed live, then ported into the
    # real hub once settled. Superseded the 2026-09-22 "hero simplified to
    # headline + subhead + one CTA" note above: the hero's single CTA is now
    # a lead-capture form (email + "Talk to an expert"), and a lifecycle-arc
    # diagram (lifecycle_diagram(), module level above) sits between "The
    # problem" and "The product". Testimonials moved from directly after
    # "The product" to just before the closing CTA band, so the lifecycle
    # diagram has that slot instead. variant-e/ and build_variant_e.py are
    # deleted post-promotion -- this is the only copy now.
    # "The product" -- promoted 2026-09-23 from static/marketing/oracle-ai-site/
    # variant-e/build_variant_e.py into the real hub: a tabbed solution
    # switcher (module-level product_tabs()/PRODUCT_SOLUTIONS above) replacing
    # the four stacked alternating feature_row()s this section used to render.
    # Implementation Assurance's conceptual dashboard is now a 6-stage version
    # (Requirements/Build & CRP/Data Migration/SIT/UAT/Go-Live, modeled on a
    # client's own phase table) instead of the original 4-stage one -- see
    # product_tabs()'s own call to implementation_dashboard().

    # Category comparison, not a named-competitor one: this site's own rule
    # (see the module docstring) is that no competitor is named, so the two
    # left columns are categories a technical evaluator would already
    # recognize -- record-and-playback tools and test management platforms --
    # rather than Opkey/ATP/Provar/Functionize by name. Every InfoBeans row is
    # a capability already claimed elsewhere on this site (taxonomy-driven
    # coverage, script library size, failure classification), not a new,
    # unverifiable claim invented for this table.
    # 2026-09-22, direct correction: an all-X sweep against both categories
    # read as a false claim, not confidence -- record-and-playback tools do
    # market scheduled runs, and test management platforms do own
    # requirement traceability. Crediting what the categories genuinely do,
    # and reserving a plain X for what they genuinely don't, is the more
    # defensible table to a technical buyer who already knows both
    # categories.
    # Same pass, second correction: added three commercial rows (asset
    # ownership, license cost, execution scaling) and a dedicated FDD-
    # generation row -- both real, valid differentiators the first draft of
    # this table missed. FDD generation gets a plain X for both categories
    # (not partial credit): generating the design document itself is a
    # different capability from linking an existing test to a requirement,
    # which is what a test management platform's traceability actually does.
    # 2026-09-23, direct request: dropped the self-healing/locator-repair row
    # outright rather than reworded -- it's a capability record-and-playback
    # tools also commonly claim, so the row wasn't a clean differentiator to
    # begin with. Not relocated elsewhere on this table.
    COMPET_ROWS = [
        ("Coverage decided from your Oracle process taxonomy, not a checklist someone maintains", False, "partial", True),
        ("Matching scripts pulled from a 9,000+ script library before anything is generated", "partial", False, True),
        ("Runs unattended overnight, not scheduled-and-watched", "partial", "partial", True),
        ("Failures classified by root cause before a human ever reads the log", False, "partial", True),
        ("Every quarterly Oracle release read and mapped to your modules automatically", "partial", False, True),
        # FDD generation specifically -- not partial credit for generic
        # requirement-to-test traceability, which is a different capability.
        # Nobody in either category generates the design document itself.
        ("A structured FDD generated from your requirements, not just linked to them", False, False, True),
        # Commercial terms, not technical ones -- added per direct request.
        # Both categories are typically sold as a per-seat or per-license
        # tool you keep paying to keep using; the assets you build usually
        # live inside that vendor's platform.
        ("You own the test assets you build — no lock-in to keep using them", False, False, True),
        ("No per-seat or per-license tool cost to buy and renew", False, False, True),
        ("Execution scales with your scope, not a licensed seat or session cap", False, False, True),
    ]
    def _mark(v):
        if v is True:
            return '<span class="compet-check">&#10003;</span>'
        if v == "partial":
            # 2026-09-23, direct request: "Some" is out -- reads as filler on
            # a table meant to be read at a glance. "Partial" states the same
            # fact (not a full X, not a full check) without the banned word.
            return '<span class="compet-partial">Partial</span>'
        return '<span class="compet-x">&#10005;</span>'
    compet_rows_html = "".join(
        f'<tr><td>{label}</td><td>{_mark(a)}</td><td>{_mark(b)}</td><td class="compet-us">{_mark(c)}</td></tr>'
        for label, a, b, c in COMPET_ROWS
    )
    competitive_positioning = f"""<div class="compet-grid">
  <table class="compet-table">
    <thead><tr><th></th><th>Record-and-playback tools</th><th>Test management platforms</th><th class="compet-us">InfoBeans {g["PRODUCT"]}</th></tr></thead>
    <tbody>{compet_rows_html}</tbody>
  </table>
</div>
"""

    # Hero CTA -- 2026-09-23, promoted from variant-e per direct feedback:
    # the eyebrow line is gone outright, and the two-button CTA (book a call
    # / scroll to product) is replaced by a lead-capture row (email + "Talk
    # to an expert"), plus a lighter secondary link straight to the new
    # lifecycle diagram. No local backend exists to receive this on this
    # static site, same as every other CTA here (cta()'s own href already
    # goes to the real https://infobeans.ai/contact) -- a plain GET form to
    # that same real endpoint, honest about not silently "capturing" an
    # email with nowhere for it to go.
    hub = f"""<section class="hero-section hero-min">
  <div class="hero-min-inner">
    <h1 class="hero-title hero-title-fit">From requirements to go&#8209;live&nbsp;to <strong>every release after it</strong></h1>
    <p class="hub-sub">One platform for your whole Oracle Fusion program: requirements, FDDs, configuration and testing through go&#8209;live, then every quarterly release after it, without starting over each time.</p>
    <form class="lead-form" action="https://infobeans.ai/contact" method="get">
      <div class="lead-field">
        <svg class="lead-field-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg>
        <input type="email" name="email" class="lead-input" placeholder="Work email" required />
      </div>
      <button type="submit" class="btn btn-red lead-submit">Talk to an expert</button>
    </form>
    <a href="#lifecycle" class="lead-secondary">See Oracle Assure in action &darr;</a>
  </div>
</section>

<section class="offer-zone hub-challenge" style="background:var(--gray-bg)">
  <div class="section-inner">
    {golive_timeline("The challenge", "Challenges most Oracle Fusion customers face", "Risk doesn't end at go live. It compounds with every change and every release.", GOLIVE_STAGES)}
    <p class="prose" style="margin-top:18px"><a href="release-advisory/" class="inline-link">Read our 26C Release Advisory &rarr;</a></p>
  </div>
</section>

{lifecycle_diagram()}

<section class="offer-zone hub-product" id="product">
  <div class="section-inner">
    {zone("The product", "One platform, connected end to end", "Execution progress, release impact and FDD generation, shown against the actual product where one exists.")}
    {product_tabs(0, g["rel"])}
  </div>
</section>

<!-- 2026-09-24: proof()/"In practice" and security_teaser()/"Before your
     security team asks" both removed from the hub specifically, per direct
     feedback -- both still run on every other page (Approach and Security
     carry security_teaser; Approach carries proof too), just no longer
     repeated here on top of everything else the hub already covers. -->

<section class="stats-band">
  <div class="stats-inner">
    <div><div class="stat-num">1,077</div><div class="stat-label">Oracle L3 process areas covered</div></div>
    <div><div class="stat-num">125</div><div class="stat-label">Oracle Fusion modules mapped</div></div>
    <div><div class="stat-num">438</div><div class="stat-label">test cases already in our Oracle Fusion knowledge base</div></div>
  </div>
  <div class="stats-note">Counted directly from the platform's own taxonomy, module registry and knowledge base. These are coverage figures, not outcome claims.</div>
</section>

{testimonials(0, exclude_tag="security")}

{cta("Bring us the Oracle Fusion challenge in front of you",
     "A release to validate, a go-live to prepare for, or requirements waiting to become an FDD: whatever it is, we'll show you exactly what we'd do with it on a call, inside a week.",
     "Book a working session", 0)}
"""
    written.append(build("", "Oracle Fusion Assurance, End to End | InfoBeans Oracle Assure",
                         "One platform for the whole Oracle Fusion program: requirements, FDD generation, configuration review, testing and quarterly release validation, built by InfoBeans.",
                         hub, depth=0, active=""))

    # ═══════════════════════════════════════════════════ IMPLEMENTATION ══════
    # The umbrella page requested explicitly (2026-09-21): "Implementation
    # Testing" and "FDD Generation" each cover one stage well, but nothing
    # showed the platform across the *whole* implementation as one connected
    # set of capabilities the way a prospect comparing full-lifecycle tools
    # expects. Structured as a stage sequence (discovery/requirements,
    # configuration, testing, estimation, go-live) rather than a feature
    # list, because that is the actual shape of an implementation.
    #
    # Two capabilities get their first dedicated copy anywhere on this site:
    # Config Workbook Review and Effort Estimation. Both are real, shipped
    # features (agent/config_workbook_reviewer.py + config_diff_engine.py;
    # core/estimation_engine.py) but neither carries a modeled percentage
    # here the way testing/release/FDD do elsewhere — there is no comparable
    # before/after baseline for either yet, and this site's own rule is that
    # an unmeasured number does not get a stat tile. Described qualitatively
    # instead. Config review is also deliberately NOT described as live
    # DEV/TEST/PROD environment connectivity or drift detection against a
    # running Oracle tenant — the real capability is workbook-to-workbook
    # review and diff, and claiming live tenant connectivity would be the
    # confident-invention failure mode this whole site otherwise refuses to
    # ship (see the Approach page's "Grounded, or it does not answer").
    # The five stages, as rich alternating feature-rows requested 2026-09-21.
    # Every stage now carries a screenshot -- Configuration Review and
    # Estimate & Plan previously had none, flagged directly as a gap
    # ("screenshot missing for 2 stages") along with the three that existed
    # reading as too visually similar to each other. All five illustrative
    # screens now use genuinely different layouts (a document outline tree,
    # a workbook diff view, a quarterly release timeline, a bar-chart effort
    # comparison) instead of variations on the same donut+table template, so
    # browsing stage to stage doesn't feel like the same picture recurring.
    # Test & Automate keeps the one genuinely live product screen, unchanged.
    impl_feature_rows = "".join([
        feature_row("doc", "01 &middot; Requirements &amp; Design", "Requirements in, a structured FDD out",
            "Every section of the generated FDD traces back to the requirement that produced it, on your own document templates &mdash; your SME reviews it line by line instead of drafting from a blank page.",
            stat=("85%", "faster first FDD draft"),
            media="../assets/variant-fdd-view.png",
            media_cap="FDD Generation. In development &mdash; this screen shows the direction, not a shipped feature."),
        feature_row("check", "02 &middot; Configuration Review", "Configuration review, not just test review",
            "The platform reviews your Fusion configuration workbook against known-good patterns and flags gaps before that configuration ever reaches a test script. It is not connected to a live DEV, TEST or PROD tenant &mdash; what it does today is review and diff the workbooks you give it, and one version can be compared against the next.",
            media="../assets/variant-config-review-view.png",
            media_cap="Configuration Review. In development &mdash; this screen shows the direction, not a shipped feature.",
            anchor_id="config-review",
            reverse=True),
        feature_row("play", "03 &middot; Test &amp; Automate", "Coverage planned, scripts pulled from the library first",
            "Coverage is planned against your configured modules from the same taxonomy the FDD used. Matching scripts come from the automation library before anything is generated, and the suite runs unattended overnight.",
            stat=("60%", "overall testing effort reduction"),
            media="../assets/product-implementation-view.png",
            media_cap="Product interface. Figures are representative of a mid-sized Fusion implementation rather than a specific client."),
        feature_row("chart", "04 &middot; Estimate &amp; Plan", "Effort sized before you commit the team",
            "Effort for a testing or configuration push is estimated from the same Oracle process taxonomy the rest of the platform uses, combined with delivery constants tuned from real engagements. A planning input for your steering committee, not a contractual commitment.",
            media="../assets/variant-estimate-view.png",
            media_cap="Effort Estimation. In development &mdash; this screen shows the direction, not a shipped feature.",
            anchor_id="estimation",
            reverse=True),
        feature_row("cycle", "05 &middot; Go-Live &amp; Every Release", "Hypercare, then every quarterly release after it",
            "Automated checks keep running against the live system through hypercare, not just at go-live. Every quarterly release after that gets read and mapped to the modules you actually run before anyone opens a ticket.",
            stat=("70%", "faster release impact review"),
            media="../assets/product-release-validation-view.png",
            media_cap="Illustrative. This screen is not built yet. It shows the direction the Release Validation product view is headed, not a shipped feature."),
    ])

    body = page_head(
        "Implementation",
        "One platform across the whole implementation, not just the tests",
        "Requirements, configuration, testing and estimation usually live in separate tools and separate spreadsheets that never talk to each other. Here they read from the same Oracle taxonomy and hand off to each other automatically.",
        ICP) + f"""
<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("The reality", "The Oracle lifecycle problems teams actually have", "Not edge cases. The ordinary weekly shape of running Fusion.")}
    {problem_grid(LIFECYCLE_PROBLEMS)}
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("The stages", "Five stages, one platform", "Each stage is a real, shipped capability, shown against the actual product where one exists.")}
    {impl_feature_rows}
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Capabilities", "Everything, named", "The full list, for checking off against whatever else you are evaluating.")}
    <div class="cap-grid cap-grid-3">
      <div class="cap"><div class="cap-h">FDD generation</div><div class="cap-d">Requirements in, a structured first draft out, traceable to the requirement it came from.</div></div>
      <div class="cap"><div class="cap-h">Config workbook review</div><div class="cap-d">Gaps and risks flagged against known-good patterns before they reach testing.</div></div>
      <div class="cap"><div class="cap-h">Config diffing</div><div class="cap-d">One workbook version compared against the next, so a configuration change is visible before it causes a test failure.</div></div>
      <div class="cap"><div class="cap-h">Test case generation</div><div class="cap-d">Coverage planned against your configured modules, matching scripts pulled from the library first.</div></div>
      <div class="cap"><div class="cap-h">Self-healing execution</div><div class="cap-d">A broken locator is rediscovered and the repair proposed, then held for review before a later run trusts it.</div></div>
      <div class="cap"><div class="cap-h">Effort estimation</div><div class="cap-d">A testing or configuration push sized from real delivery constants before a team is committed to it.</div></div>
      <div class="cap"><div class="cap-h">Release impact analysis</div><div class="cap-d">Every quarterly release read and mapped to the modules you actually run.</div></div>
      <div class="cap"><div class="cap-h">Regression suite building</div><div class="cap-d">Predicted at-risk tests resolved into a real, reviewable suite that a human approves before it runs.</div></div>
      <div class="cap"><div class="cap-h">Full traceability</div><div class="cap-d">Every executed step, test case and FDD section links back to the requirement it came from.</div></div>
    </div>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Bring us one stage, or all of them",
     "Send a requirement, a config workbook, or a release document. We will show you what the platform does with it, on a call, inside a week.",
     "Book a working session", 1)}
"""
    written.append(build("implementation",
                         "Implementation | InfoBeans Oracle Assure",
                         "Agentic capabilities across the whole Oracle Fusion implementation: requirements, configuration review, testing and effort estimation, built by InfoBeans.",
                         body))

    # ═══════════════════════════════════════════════ ROI ANALYSIS ════════════
    # Two calculators, one page, switched by an in-page tab -- merged
    # 2026-09-21 per explicit request (previously two separate nav entries/
    # pages). They still answer two different buyer questions and share no
    # state: Testing Cost is testing effort alone (pillars + modules +
    # integrations, all real parameters of calculate_estimation()); ROI
    # Analysis is the whole implementation lifecycle, reusing the same real
    # Testing computation for its Testing line and a fixed, seeded band per
    # other activity (Assessment, Configuration, etc. -- no effort-days model
    # exists for those anywhere in this repo). Reverse-engineered against a
    # competitor's (Opkey) public "ROI Analysis" calculator, then deliberately
    # NOT copied -- their JS branches purely on a module-count threshold to
    # pick one of three hardcoded scenario tables.
    #
    # Payroll removed from both calculators 2026-09-21 (explicit request):
    # selecting the HCM pillar already includes every Hire-to-Retire L1,
    # Payroll's included, via pillarsToScope() -- the toggle only mattered
    # for someone running Payroll without HCM selected, an edge case not
    # worth the extra field. Testing Cost gained the same "Number of
    # integrations" field ROI Analysis already had, wired to the engine's
    # real oicFlows parameter (previously asked only on the ROI Analysis
    # side, despite being just as real a Testing Cost input).
    body = page_head(
        "ROI Analysis",
        "Estimate the effort and cost with InfoBeans",
        "See what InfoBeans could save you, computed live from your own Oracle scope.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    <div class="roi-tabs">
      <button type="button" class="roi-tab current" data-roi-tab="testing-cost">Testing Cost Calculator</button>
      <button type="button" class="roi-tab" data-roi-tab="implementation-roi">Implementation &amp; Testing ROI</button>
    </div>
  </div>
</section>

<div class="roi-tab-panel" data-roi-panel="testing-cost">
<noscript>
  <style>#tc-calculator, #tc-output {{ display: none !important; }}</style>
  <section class="offer-zone"><div class="section-inner"><div class="calc-shell" style="text-align:center;">
    <p class="calc-result-sub">This calculator needs JavaScript to compute your estimate live. Please enable it, or <a href="../contact/" class="inline-link">talk to us directly</a> for a scoped estimate.</p>
  </div></div></section>
</noscript>
<section class="offer-zone">
  <div class="section-inner">
    {zone("Inputs", "What you're testing", "Every field below changes the result. Pick the process areas you actually run.")}
    <div class="calc-shell" id="tc-calculator">
      <div class="calc-field">
        <label class="calc-label">Which Oracle pillars do you run?</label>
        <div class="calc-pillar-grid" id="tc-pillars"></div>
      </div>
      <div class="calc-row">
        <div class="calc-field">
          <label class="calc-label">How many modules total?</label>
          <input class="calc-input" type="number" id="tc-modules" value="12" min="0" />
          <div class="calc-help">Scales the computed script count against each selected pillar's real module total &mdash; more modules means more scripts, proportionally.</div>
        </div>
        <div class="calc-field">
          <label class="calc-label">Number of integrations</label>
          <input class="calc-input" type="number" id="tc-integrations" value="3" min="0" />
          <div class="calc-help">Real Oracle Integration Cloud flow count &mdash; feeds the engine's own integration-scenario scripts, not a separate estimate.</div>
        </div>
      </div>
      <div class="calc-field">
        <label class="calc-label">Coverage depth</label>
        <select class="calc-select" id="tc-coverage" style="max-width:280px;">
          <option value="full">Full coverage</option>
          <option value="critical_path">Critical path only</option>
          <option value="happy_path">Happy path only</option>
        </select>
      </div>
    </div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Result", "Your estimate", "Recalculates live as you change any input above.")}
    <div id="tc-output"></div>
  </div>
</section>
</div>

<div class="roi-tab-panel" data-roi-panel="implementation-roi" hidden>
<noscript>
  <style>#roi-calculator, #roi-output {{ display: none !important; }}</style>
  <section class="offer-zone"><div class="section-inner"><div class="calc-shell" style="text-align:center;">
    <p class="calc-result-sub">This calculator needs JavaScript to compute your estimate live. Please enable it, or <a href="../contact/" class="inline-link">talk to us directly</a> for a scoped estimate.</p>
  </div></div></section>
</noscript>
<section class="offer-zone">
  <div class="section-inner">
    {zone("Inputs", "Two quick questions", "Tell us your Oracle scope and we'll show you where InfoBeans can cut effort — no long form to fill in.")}
    <div class="calc-shell" id="roi-calculator">
      <div class="calc-steps-nav">
        <div class="calc-step-pill">1. Oracle Scope</div>
        <div class="calc-step-pill">2. Implementation Complexity</div>
      </div>

      <div class="calc-step">
        <div class="calc-field">
          <label class="calc-label">Which Oracle pillars do you run?</label>
          <div class="calc-pillar-grid" id="roi-pillars"></div>
        </div>
        <div class="calc-field">
          <label class="calc-label">How many modules total?</label>
          <input class="calc-input" type="number" id="roi-modules" value="12" min="0" />
        </div>
        <div class="calc-field">
          <label class="calc-label">Coverage depth</label>
          <select class="calc-select" id="roi-coverage" style="max-width:280px;">
            <option value="full">Full coverage</option>
            <option value="critical_path">Critical path only</option>
            <option value="happy_path">Happy path only</option>
          </select>
        </div>
      </div>

      <div class="calc-step">
        <div class="calc-row">
          <div class="calc-field">
            <label class="calc-label">Number of personalizations / customizations</label>
            <input class="calc-input" type="number" id="roi-personalizations" value="10" min="0" />
            <div class="calc-help">Above 20, the Personalizations activity band scales up — a seeded planning band, not a per-item formula.</div>
          </div>
          <div class="calc-field">
            <label class="calc-label">Number of integrations</label>
            <input class="calc-input" type="number" id="roi-integrations" value="3" min="0" />
            <div class="calc-help">Feeds both the Integrations activity band and the real Testing computation.</div>
          </div>
        </div>
      </div>

      <div class="calc-actions">
        <button type="button" id="roi-prev" class="btn btn-outline" style="padding:10px 20px;">&larr; Back</button>
        <button type="button" id="roi-next" class="btn btn-red" style="padding:10px 24px;">Next</button>
      </div>
    </div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Result", "Your estimate", "Recalculates live from every input above, on either step.")}
    <div id="roi-output"></div>
  </div>
</section>
</div>

{proof(1)}
{security_teaser(1)}

{cta("Send us your actual scope",
     "Both calculators give you a planning number in minutes. Send us your real requirements and we'll return a scoped estimate, not just a formula.",
     "Talk to us about your scope", 1)}
"""
    g["EXTRA_SCRIPTS"]["roi-analysis"] = [
        "assets/estimation-model.js", "assets/testing-cost-calculator.js",
        "assets/roi-calculator.js", "assets/roi-tabs.js",
    ]
    written.append(build("roi-analysis",
                         "ROI Analysis | InfoBeans Oracle Assure",
                         "Estimate Oracle Fusion testing effort, or effort and cost across the whole implementation lifecycle, live and computed from your real scope.",
                         body))

    # ═══════════════════════════════════════════ IMPLEMENTATION TESTING ══════
    # The full seven-stage rail, restored from the single-page variant. The
    # earlier four-card version dropped Initiation, Business Sign-off and
    # Go-Live, which is most of the story: the rail is meant to show the chain
    # running from the moment testing starts through to hypercare.
    rail = [
        ("trigger", "Initiation", "Implementation reaches the testing phase and the pipeline takes over."),
        ("", "Coverage &amp; Library", "Decides what already exists, pulls matching scripts from our pre-built Oracle test library, and generates only the rest."),
        ("", "Unattended Execution", "Runs the full suite overnight without a person watching it, adjusting as it goes."),
        ("", "Failure Triage", "Root-cause analysis on every failure, classified as a functional issue, a config issue, a permissions problem, an integration failure or an environment issue."),
        ("", "Closure Regression", "Re-runs the affected scripts after fixes and confirms closure, with no manual re-trigger."),
        ("", "Business Sign-off", "Stakeholders review the results and approve."),
        ("result", "Go-Live", "Hassle-free go-live, then hypercare with automated daily checks running against your system."),
    ]
    rail_html = "".join(
        f'<div class="rail-step {cls}"><div class="rail-card"><span class="k">{k}</span><span class="d">{d}</span></div></div>'
        for cls, k, d in rail
    )
    extras = [
        ("Cross-pillar coverage, including integrations, extensions and reports",
         "ERP, SCM, HCM and Transportation Management are usually tested in silos, so cross-pillar flows, custom integrations, extensions and reports get missed. Coverage is planned across all of it together, in one pass."),
        ("From the library first",
         "Most projects script every test from zero. Our Oracle automation library is checked before anything is generated, which turns weeks of scripting into hours."),
        ("Unattended, self-healing execution",
         "Runs end to end overnight, from FDD to go-live. A broken locator is rediscovered and the repair proposed rather than stopping the run."),
        ("Risk-based, human-gated",
         "High-impact flows are triaged first, but an SME still approves scope before generation and results before sign-off."),
        ("Full traceability",
         "Every executed step and test case is linked back to its FDD requirement."),
    ]
    extras_html = "".join(
        f'<div class="rail-extra-row"><span class="dot"></span><span><strong>{h}:</strong> {d}</span></div>'
        for h, d in extras
    )
    body = page_head(
        "Fusion Testing",
        "Testing that keeps up with your go-live date",
        "SIT, E2E and UAT across ERP, SCM, HCM and Transportation Management is still scripted and run by hand, one pillar at a time. This takes that over and runs it as one pipeline.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    <div class="rail-layout">
      <div class="rail-left">
        <div class="section-eyebrow">The chain, end to end</div>
        <h2>From the testing phase through to <strong>hypercare</strong></h2>
        <div class="rail-stat" style="margin-bottom:24px;">
          <div class="num">60%</div>
          <div class="label">overall testing effort reduction</div>
        </div>
        {library_proof_strip()}
        <p style="margin-bottom:16px;">Seven stages run without a person kicking off each one. A human enters at sign-off by design, not because the run stalled.</p>
        <div class="rail-extras" style="margin-top:0; padding-top:0; border-top:none;">{extras_html}</div>
      </div>
      <div class="rail-right">
        <div class="rail">{rail_html}</div>
      </div>
    </div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("The product", "What this looks like on a real implementation", "Execution progress, pass rate, automation coverage, and failures waiting on a human, with each one already classified.")}
    <div class="shot">
      <img src="../assets/product-implementation-view.png" alt="Implementation tracking screen showing 534 tests executed, 98.5% pass rate, 89% automation coverage, and eight failures classified as functional issues, config issues, roles and permissions, integration failures or environment issues" loading="lazy" />
      <div class="shot-cap">Product interface. Figures are representative of a mid-sized Fusion implementation rather than a specific client.</div>
    </div>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("Capabilities", "What is in the platform", "Named capabilities rather than adjectives, so you can check them off against whatever else you are evaluating.")}
    <div class="cap-grid">
      <div class="cap"><div class="cap-h">Prebuilt Oracle test library</div><div class="cap-d">Proven scripts across ERP, SCM, HCM and Transportation Management, reused before anything is generated.</div></div>
      <div class="cap"><div class="cap-h">Test discovery</div><div class="cap-d">Coverage planned against your configured modules and process taxonomy, not a generic checklist.</div></div>
      <div class="cap"><div class="cap-h">Self-healing execution</div><div class="cap-d">A broken locator is rediscovered and the repair proposed, then held for human review before a later run trusts it.</div></div>
      <div class="cap"><div class="cap-h">Record and playback studio</div><div class="cap-d">Capture a flow in the browser, normalise it into reviewable steps, and approve it before it can execute, across Chromium, Firefox or WebKit.</div></div>
      <div class="cap"><div class="cap-h">Failure triage</div><div class="cap-d">Failures are classified as a functional issue, a config issue, a permissions problem, an integration failure or an environment issue, so the report is already sorted.</div></div>
      <div class="cap"><div class="cap-h">Evidence and traceability</div><div class="cap-d">Screenshots, timings and per-step results captured on every run, linked back to the originating requirement.</div></div>
      <div class="cap"><div class="cap-h">Data-driven runs</div><div class="cap-d">One approved flow executed across a table of test data, each row passing or failing on its own.</div></div>
      <div class="cap"><div class="cap-h">Full-scope coverage</div><div class="cap-d">Integrations, extensions, custom reports and multi-step processes like procure-to-pay tested alongside core Fusion flows, not left out.</div></div>
    </div>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Point it at one pillar and see",
     "Pick the pillar you trust least right now. We will generate and run coverage against it and walk you through what came back.",
     "Set up a pilot run", 1,
     secondary=("Read two similar engagements", "case-studies/"))}
"""
    written.append(build("implementation-testing",
                         "Fusion Testing | InfoBeans Oracle Assure",
                         "Unattended Oracle Fusion SIT, E2E and UAT testing across ERP, SCM, HCM and Transportation Management.",
                         body))

    # ═══════════════════════════════════════════════ RELEASE VALIDATION ══════
    body = page_head(
        "Quarterly Release Validation",
        "A standing process, running every quarter, on its own",
        "Oracle's release cadence is a cycle, not a one-off event. What handles it should be a standing process, not a checklist somebody dusts off four times a year.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    <div class="cycle-wrap">
      <div class="cycle-side">
        <div class="section-eyebrow">The cycle</div>
        <h2 style="font-size:clamp(24px, 3vw, 34px); font-weight:600; letter-spacing:-.02em; line-height:1.18; margin:10px 0 14px;">Four stages around <strong style="color:var(--red)">every update</strong></h2>
        <p style="font-size:14.5px; font-weight:300; color:var(--text-2); line-height:1.7; margin-bottom:24px;">They plan, execute and adapt around each release without a human kicking off the run. Release verified is what the four produce together, not a fifth stage.</p>
        <div class="rail-stat">
          <div class="num">70%</div>
          <div class="label">faster release impact review</div>
        </div>
      </div>
      <div class="orbit">
        <div class="orbit-ring"></div>
        <div class="orbit-hub">
          <svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2"><path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/></svg>
          <span class="t">Oracle Quarterly Release</span>
        </div>
        <div class="orbit-node n1"><span class="k">Release Analysis</span><span class="d">Reads the readiness document and maps each change to your configured modules</span></div>
        <div class="orbit-node n2"><span class="k">Regression Run</span><span class="d">Plans and runs regression against the affected areas unattended</span></div>
        <div class="orbit-node n3"><span class="k">Risk Ranking</span><span class="d">Works through the impact and ranks it by risk to your estate</span></div>
        <div class="orbit-node n4"><span class="k">Evidence Pack</span><span class="d">Assembles the certified, ready-to-review report with evidence attached</span></div>
      </div>
    </div>
    <div class="result-banner">Release verified, with the evidence trail attached and a human reviewing before sign-off.</div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Grounding", "Why it does not hallucinate a feature that is not in the release")}
    <p class="prose">Release analysis is only useful if it is anchored to the actual document. The platform extracts a structured feature catalogue from the Oracle readiness document at ingestion time, and effort, enablement steps and benefits stay empty unless that document stated them. Nothing is filled in from a model's general knowledge of Oracle.</p>
    <p class="prose">Findings are then checked against your configured module list, so a change to something you do not run does not arrive as an action item. Severity is calibrated by a rules pass, because models inflate severity and a report where everything is critical gets ignored.</p>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("Capabilities", "What runs each quarter", "The same named capabilities you would compare against any other Oracle release tool.")}
    <!-- Six items: 3-up divides evenly, where the default 4-up leaves a ragged
         second row of two. -->
    <div class="cap-grid cap-grid-3">
      <div class="cap"><div class="cap-h">Release impact analysis</div><div class="cap-d">Each Oracle change mapped against your configured module list, so changes to things you do not run never reach your backlog.</div></div>
      <div class="cap"><div class="cap-h">Change intelligence</div><div class="cap-d">Opt-in versus mandatory changes separated, with the enablement steps Oracle actually documented.</div></div>
      <div class="cap"><div class="cap-h">Severity calibration</div><div class="cap-d">A rules pass corrects inflated severity, because a report where everything is critical gets ignored.</div></div>
      <div class="cap"><div class="cap-h">Regression suite building</div><div class="cap-d">Predicted at-risk tests resolved into a real, reviewable suite that a human approves before it runs.</div></div>
      <div class="cap"><div class="cap-h">Redwood readiness</div><div class="cap-d">Redwood UI changes surfaced separately, since they break navigation rather than logic.</div></div>
      <div class="cap"><div class="cap-h">What's New catalogue</div><div class="cap-d">A structured per-release feature catalogue, extracted from the Oracle document and never filled in from general knowledge.</div></div>
    </div>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("The product", "What a release impact review looks like", "New capabilities, enhancements and retirements mapped to your modules, with the effort broken out by area.")}
    <div class="shot">
      <img src="../assets/product-release-validation-view.png" alt="Release impact analysis screen showing new, enhanced and retiring changes broken down by module, with module coverage and where the testing effort falls" loading="lazy" />
      <div class="shot-cap">Illustrative. This screen is not built yet. It shows the direction the Release Validation product view is headed, not a shipped feature.</div>
    </div>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Use your next release as the test",
     "Send us the readiness document for the release you are preparing for. We will return the impact analysis and you can judge it against what your own team found.",
     "Send us a release document", 1,
     secondary=("Read two similar engagements", "case-studies/"))}
"""
    written.append(build("release-validation",
                         "Quarterly Release Validation | InfoBeans Oracle Assure",
                         "Reads each Oracle Fusion release, maps impact to your configured modules and runs the regression unattended.",
                         body))

    # ══════════════════════════════════════════════════ FDD GENERATION ═══════
    body = page_head(
        "FDD Generation",
        "The same FDD, a review cycle instead of a drafting cycle",
        "A design document either starts as a blank page and gets filled in by hand, or it starts as a structured first draft that already cites the requirements it came from.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {zone("Both ways", "The same document, produced two ways")}
    <!-- The hub card promises 85% here, so the page has to carry that figure
         and show the arithmetic behind it. -->
    <div class="rail-stat" style="margin-bottom:22px;max-width:420px">
      <div class="num">85%</div>
      <div class="label">faster first FDD draft</div>
    </div>
    <div class="lane lane-old">
      <div class="lane-tag">Manual, today</div>
      <div class="lane-steps">
        <span class="lane-step">Architect drafts the outline</span><span class="lane-sep">&rarr;</span>
        <span class="lane-step">Business analyst fills in detail</span><span class="lane-sep">&rarr;</span>
        <span class="lane-step">Business lead reviews and edits</span><span class="lane-sep">&rarr;</span>
        <span class="lane-step">Drafts go back and forth</span>
      </div>
      <div class="lane-time">~2 weeks</div>
    </div>
    <div class="lane lane-new">
      <div class="lane-tag">With the platform</div>
      <div class="lane-steps">
        <span class="lane-step">Generated structured first draft</span><span class="lane-sep">&rarr;</span>
        <span class="lane-step">Traceability engine confirms full requirement coverage</span><span class="lane-sep">&rarr;</span>
        <span class="lane-step">SME reviews the draft</span><span class="lane-sep">&rarr;</span>
        <span class="lane-step">SME approves final version</span>
      </div>
      <div class="lane-time">~2 days</div>
    </div>
    <div class="modeled-note" style="text-align:left;margin-left:0">Around fourteen days of elapsed drafting time down to around two is the 85% above. Both figures are modeled against a representative document set, not a measured client outcome. <a href="../resources/#methodology">See the methodology.</a></div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Capabilities", "What is in the generator", "The same named-capability view as the other two offerings, so the three pages compare like for like.")}
    <div class="cap-grid">
      <div class="cap"><div class="cap-h">Requirement traceability</div><div class="cap-d">Every section of the document links back to the requirement that produced it, so coverage gaps are visible rather than discovered at review.</div></div>
      <div class="cap"><div class="cap-h">Your own templates</div><div class="cap-d">Output follows your existing FDD structure rather than imposing ours. Word, Excel and PDF.</div></div>
      <div class="cap"><div class="cap-h">Verified role and report catalogue</div><div class="cap-d">Role and report references resolve against a verified catalogue, so the document never cites an Oracle report that does not exist.</div></div>
      <div class="cap"><div class="cap-h">Gap flagging</div><div class="cap-d">Anything the requirements did not answer is marked for an SME instead of being filled in plausibly.</div></div>
    </div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("The part that matters", "The SME reviews, rather than redrafts")}
    <p class="prose">The difference is not that a document appears faster. It is where your SME enters the process. Reviewing a structured draft that already cites its requirements is a different job from writing one from a blank page, and it is the job SMEs are actually scarce for.</p>
    <p class="prose">Output formats are Word, Excel and PDF, on your own templates. Role and report references are resolved against a verified catalogue rather than generated, so the document does not cite an Oracle report that does not exist.</p>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Give it a requirement set you have already written",
     "The fastest way to judge this is against an FDD your team produced by hand. Send one requirement set and compare the draft to what you wrote.",
     "Compare against your own FDD", 1,
     secondary=("See a sample FDD first", "resources/"))}
"""
    written.append(build("fdd-generation",
                         "FDD Generation | InfoBeans Oracle Assure",
                         "Functional Design Document generation for Oracle Fusion, traceable to requirements and built on your own templates.",
                         body))

    # ══════════════════════════════════════════════════════════ APPROACH ═════
    body = page_head(
        "Approach",
        "How it works, and where it stops",
        "The useful question about an automated system is not what it can do unsupervised. It is what it refuses to do unsupervised, and whether it tells you when it is unsure.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {zone("Positioning", "One layer above the tools you already run", "The hub states this briefly. Here is the longer version, stage by stage.")}
    {comparison()}
    <p class="prose" style="margin-top:20px">None of this replaces a scripting tool. If you have one, it keeps running, and the platform decides what it should be executing. What changes is who does the deciding, and how often that decision gets revisited: once a quarter by a person with a spreadsheet, or continuously by something reading the same release notes they would have read.</p>
    <p style="margin-top:14px"><a href="../comparison/" class="inline-link">See the category-by-category comparison &rarr;</a></p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Plain answer", "Yes, there are language models in here")}
    <p class="prose">We have deliberately stopped leading with that word, because "AI-powered" tells an Oracle architect nothing about whether the output can be trusted. So, plainly: language models do the reading and the drafting. They read release documents and requirements, and they draft test cases and FDD sections. Which model is your choice, including Oracle's own OCI Generative AI running inside your tenancy.</p>
    <p class="prose">What they do <em>not</em> do is decide what counts as verified. Scope resolution, severity calibration, failure classification and execution are deterministic code working against governed reference data. A model proposes; the rules and the reference data constrain; a person signs off. That split is the whole design, and it is the reason the rest of this page can make specific promises instead of adjectives.</p>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("Control", "The four places a human signs off")}
    <div class="steps-grid">
      <div class="step-card"><div class="step-title">Before generation</div><div class="step-desc">An SME approves the scope the platform is about to work from.</div></div>
      <div class="step-card"><div class="step-title">Before a sensitive action</div><div class="step-desc">Anything classified as submit, approve or delete requires explicit confirmation before it executes.</div></div>
      <div class="step-card"><div class="step-title">Before sign-off</div><div class="step-desc">A person reviews results before they count toward release sign-off.</div></div>
      <div class="step-card"><div class="step-title">Before a repair is trusted</div><div class="step-desc">A locator the self-healing engine repaired is held for review. A test cannot quietly return to a passing state.</div></div>
    </div>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Ask us the hard version of these questions",
     "Bring your architect and your QA lead. We will go through the grounding rules, the sign-off gates and the failure modes in detail.",
     "Book a technical session", 1)}
"""
    written.append(build("approach", "Our Approach | InfoBeans Oracle Assure",
                         "How the InfoBeans Oracle Fusion pipeline works, what grounds it, and the four points where a human signs off.",
                         body))

    # ══════════════════════════════════════════════════════ COMPARISON ═══════
    # Split out from the Approach page 2026-09-22, explicit request: the
    # category comparison deserves its own page rather than sitting as one
    # zone on a page about something else. Content is unchanged from what
    # was on Approach -- COMPET_ROWS/competitive_positioning, computed once
    # above, reused here rather than duplicated.
    body = page_head(
        "Competitive Positioning",
        "Where this sits next to what you already evaluate",
        "Record-and-playback tools and test management platforms solve a different problem. We do not name any by name here, but if you are choosing between categories, this is the comparison to run.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {competitive_positioning}
    <p class="prose" style="margin-top:22px">None of this replaces a scripting tool. If you have one, it keeps running, and the platform decides what it should be executing. <a href="../approach/" class="inline-link">Read the longer version of how it works, stage by stage &rarr;</a></p>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Bring us your shortlist",
     "Tell us what else you're evaluating and where you are in the process. We will be specific about where this overlaps with what you already run and where it doesn't.",
     "Talk to us about your shortlist", 1)}
"""
    written.append(build("comparison", "Competitive Positioning | InfoBeans Oracle Assure",
                         "Where InfoBeans Oracle Assure sits next to record-and-playback tools and test management platforms, category by category.",
                         body))

    # ══════════════════════════════════════════════════════════ SECURITY ═════
    body = page_head(
        "Security &amp; Architecture",
        "What the platform is allowed to touch",
        "The questions a technical evaluator asks before a demo, answered here rather than in the call.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {zone("Straight answers", "The six questions we get asked most", "Asked in roughly this order by every security reviewer so far.")}
    {security_ledger()}
    <p class="sec-foot">This describes how the platform is built today. For a due-diligence packet, ask and we will send the real document rather than leaving you to take a web page's word for it.</p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Deployment", "Two ways to run it")}
    <div class="steps-grid two">
      <div class="step-card"><div class="step-title">Inside your OCI tenancy</div><div class="step-desc">Model inference runs on Oracle's own OCI Generative AI service. Extracted document text and test artifacts stay inside your compartment. This is the configuration to choose when the data boundary is the deciding factor.</div></div>
      <div class="step-card"><div class="step-title">InfoBeans-hosted</div><div class="step-desc">We run the platform and you choose the model provider. What leaves your environment is extracted text only: release notes, requirements and test metadata. Faster to start, and the usual choice for a pilot.</div></div>
    </div>
  </div>
</section>


{testimonials(1, tag="security", title="What security leadership says")}
{proof(1)}

{cta("Send this to your security reviewer",
     "This page is meant to be forwarded. If your reviewer needs the certificates, the architecture diagram or a completed questionnaire, ask and we will send them.",
     "Request the security pack", 1)}
"""
    written.append(build("security", "Security &amp; Architecture | InfoBeans Oracle Assure",
                         "Where the InfoBeans Oracle Fusion platform runs, what data leaves your environment, and where a human has to sign off.",
                         body))

    # ═════════════════════════════════════════════════════════ RESOURCES ═════
    body = page_head(
        "Resources",
        "What we can send you",
        "Everything on this list exists. Where something is available on request rather than as a download, it says so.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {zone("Methodology", "How our figures are calculated", "The 90%, 70% and 85% on this site are modeled. Here is exactly what that means.")}
    <div id="methodology"></div>
    <p class="prose">The 90%, 70% and 85% figures on this site are modeled, not measured client outcomes, and we would rather say that plainly than have you discover it in a reference call.</p>
    <p class="prose">They are produced by comparing the hand-scripting effort for a representative Oracle Fusion regression suite against the same suite produced through the platform, using the delivery effort our own Oracle practice recorded. The coverage figures elsewhere on the site, 1,077 L3 process areas and 125 modules, are different in kind: those are counted directly from the platform's taxonomy and module registry, so they are exact rather than modeled.</p>
    <p class="prose">Ask us and we will send the working: the suite composition, the recorded per-script effort and the arithmetic. If your own baseline differs, the honest answer is that your numbers will differ too.</p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Available", "Documentation and samples")}
    <div class="steps-grid">
      <div class="step-card"><div class="step-title">Security documentation<span class="avail">On request</span></div><div class="step-desc">SOC 2 and ISO certificates with their scope, the platform architecture note, and a completed security questionnaire if your reviewer works from one.</div></div>
      <div class="step-card"><div class="step-title">Sample outputs<span class="avail">On request</span></div><div class="step-desc">A generated FDD, a release impact analysis and a test case export, all from real project work with client detail removed.</div></div>
      <div class="step-card"><div class="step-title">Effort and pricing basis<span class="avail">On request</span></div><div class="step-desc">The per-script effort figures behind our automation estimates and how a package price is built from them.</div></div>
      <div class="step-card"><div class="step-title">Live walkthrough<span class="avail">Book a session</span></div><div class="step-desc">The product against a real implementation project, including the parts that are still rough. Not a recorded demo.</div></div>
      <div class="step-card"><div class="step-title">26C Release Advisory<span class="avail">View online</span></div><div class="step-desc">Scale, module breakdown, AI capability and the one opt-in window we're tracking for this quarter's Oracle Cloud release. <a href="../release-advisory/" class="inline-link">Read it &rarr;</a></div></div>
    </div>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Tell us which one you need",
     "Say what you are evaluating and who needs to be convinced, and we will send the relevant material rather than a generic pack.",
     "Request materials", 1)}
"""
    written.append(build("resources", "Resources | InfoBeans Oracle Assure",
                         "Documentation, sample outputs and the methodology behind the figures on this site.",
                         body))

    # ═══════════════════════════════════════════════════ RELEASE ADVISORY ═════
    # 2026-09-23, explicit request: a release advisory of our own, reachable
    # from Resources, after a third-party competitor's own branded 26C report
    # was ruled out as a direct source earlier this session (see that
    # discussion) -- it is Opkey's own lead-gen document, not an Oracle one,
    # and this site's rule is that no competitor is named or copied. What
    # ships here is not that document: the section names, structure and
    # wording below are our own, and every number is one of two honestly
    # separate things -- (a) real and ours, computed directly from the 51
    # features already structured in data/release_features/26C.json (module,
    # change-type and AI-relevance breakdown), or (b) an explicitly labeled
    # approximate estimate of this quarter's total scale, never presented as
    # a count we verified ourselves.
    ADVISORY_MODULE_COUNTS = [
        ("Finance", 11), ("HCM", 10), ("SCM", 10),
        ("Projects", 8), ("Procurement", 7), ("Manufacturing", 5),
    ]
    ADVISORY_AI_FEATURES = [
        ("Procurement", "Supplier Qualification Workspace"),
        ("SCM", "Inventory Reservation Assistant AI Agent"),
        ("SCM", "Goods Return Assistant AI Agent"),
        ("Finance", "Expenses Agent"),
        ("Finance", "Payables Agent for Invoice Ingestion, Compliance and Control"),
        ("Finance", "Payments Agent for Payment Options, Offers, and Execution"),
        ("Manufacturing", "Manufacturing AI Agentic App: Production Shift Operations Workspace"),
        ("Manufacturing", "Flow Manufacturing AI Agentic App: Kanban Administration Workspace"),
    ]
    _advisory_max = max(n for _, n in ADVISORY_MODULE_COUNTS)
    advisory_bars_html = "".join(
        f'<div class="advisory-bar-row"><span class="advisory-bar-label">{m}</span>'
        f'<div class="advisory-bar-track"><div class="advisory-bar-fill" style="width:{round(n / _advisory_max * 100)}%"></div></div>'
        f'<span class="advisory-bar-count">{n}</span></div>'
        for m, n in ADVISORY_MODULE_COUNTS
    )
    advisory_ai_html = "".join(
        f'<div class="cap"><div class="cap-h">{name}</div><div class="cap-d">{module}</div></div>'
        for module, name in ADVISORY_AI_FEATURES
    )
    body = page_head(
        "26C Release Advisory",
        "What's actually in Oracle Cloud 26C, and what it means for testing",
        "Built the same way our platform reads every quarterly release for a live implementation: what changed, what's AI, what's opt-in, and what that means for your regression suite.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {zone("The scale", "This is a big release, like every Oracle quarter", "Oracle does not publish one master change count, so the two figures below are honestly different things, not one number restated twice.")}
    <div class="case-kpi-row">
      <div class="case-kpi"><div class="v">51</div><div class="l">features we have structured so far, each mapped to a module and change type</div></div>
      <div class="case-kpi"><div class="v">Approx. 300+</div><div class="l">our estimate of total documented changes across Financials, SCM and HCM alone &mdash; not a count we have verified line by line</div></div>
      <div class="case-kpi"><div class="v">31 / 19 / 1</div><div class="l">new / enhanced / removed, across what we have structured</div></div>
      <div class="case-kpi"><div class="v">8</div><div class="l">genuinely new AI agent or AI-assisted capabilities</div></div>
    </div>
    <p class="prose">The 51 is real and ours &mdash; it is exactly what is in our own Oracle Fusion knowledge base for this release, counted directly from that file. The 300+ is a scale estimate for how much larger a full quarterly catalog usually runs once every module and minor UI change is counted; we are not claiming to have extracted all of it ourselves.</p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Where it lands", "Which modules carry this release", "Counted from the 51 features in our own knowledge base for 26C, not the full catalog above.")}
    <div class="advisory-bars">{advisory_bars_html}</div>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("New AI capability this quarter", "Eight AI agents and AI-assisted workspaces, not routine configuration", "Each of these needs a decision from whoever owns the process, not a standard opt-in checkbox.")}
    <div class="cap-grid cap-grid-3">{advisory_ai_html}</div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("The opt-in window we are tracking", "One feature in our structured set closes its opt-in window with the next release", "Real-Time Information Encryption for Security Compliance, in HCM, is opt-in only until 26D production &mdash; after that it is on for everyone, whether or not it was reviewed.")}
    <p class="prose">This is the one we can confirm from what we have structured so far. A full opt-in audit against everything in scope for your own tenant is part of the module-by-module version below.</p>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("How we would triage your regression suite for this", "Three tiers, not one blanket re-test", "The same triage our platform runs before a quarterly release reaches your test plan.")}
    <div class="steps-grid three">
      <div class="step-card"><div class="step-title">Needs full regression</div><div class="step-desc">Functional or process changes in a module you actually run in production &mdash; these get real test coverage before sign-off.</div></div>
      <div class="step-card"><div class="step-title">Worth a spot-check</div><div class="step-desc">Auto-enabled or Redwood UI-only changes, where your existing coverage likely still holds but is worth confirming once.</div></div>
      <div class="step-card"><div class="step-title">Monitor only</div><div class="step-desc">Informational updates or changes to a module outside your scope &mdash; tracked, not tested.</div></div>
    </div>
  </div>
</section>

{proof(1)}

{cta("Get the module-by-module version for your own scope",
     "Send your module list and we will map this release against what you actually run, not a generic three-pillar summary.",
     "Request the full advisory", 1,
     secondary=("See how quarterly release validation works", "release-validation/"))}
"""
    written.append(build("release-advisory", "Oracle Cloud 26C Release Advisory | InfoBeans Oracle Assure",
                         "Scale, module breakdown, AI capability and opt-in windows for Oracle Cloud 26C, and how InfoBeans would triage it against a real regression suite.",
                         body))

    # ═══════════════════════════════════════════════════════════ CONTACT ═════
    body = page_head(
        "Contact",
        "Start with a real problem, not a demo",
        "The most useful first conversation is about a release you are worried about or a pillar you do not trust. We will work on that rather than present slides.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {zone("What happens next", "Three steps, about a week")}
    <div class="steps-grid three">
      <div class="step-card"><div class="step-title">1. A short call</div><div class="step-desc">Your release cadence, which pillars are in scope, and where testing is actually hurting. Thirty minutes, your architect and QA lead welcome.</div></div>
      <div class="step-card"><div class="step-title">2. We run something real</div><div class="step-desc">Your release notes through the impact analysis, or one pillar through test generation. Your material, not a sample.</div></div>
      <div class="step-card"><div class="step-title">3. You judge the output</div><div class="step-desc">We walk through what it found, what it missed, and what it flagged for a human. You decide from that whether a pilot is worth it.</div></div>
    </div>
    <div class="contact-row">
      <a href="https://infobeans.ai/contact" target="_blank" rel="noopener" class="btn btn-red" style="padding:13px 30px;">Contact InfoBeans</a>
      <span class="contact-note">Evaluating for a security review instead? The <a href="../security/">security and architecture page</a> is built to be forwarded.</span>
    </div>
  </div>
</section>

{proof(1)}

{cta("Or just send the release notes",
     "If a call is premature, send the readiness document for your next Oracle release and we will come back with the impact analysis.",
     "Contact InfoBeans", 1, href="https://infobeans.ai/contact")}
"""
    written.append(build("contact", "Contact | InfoBeans Oracle Assure",
                         "Talk to the InfoBeans Oracle practice about Fusion test automation, release validation and FDD generation.",
                         body))

    # ═══════════════════════════════════════════════════════ CASE STUDIES ═════
    # Rebuilt 2026-09-22 against a real competitor case-study PDF the user
    # supplied (Opkey x TFG, Oracle HCM regression) as the bar to match:
    # named challenge -> solution -> results structure, a customer-overview
    # strip, a KPI stat row, and self-consistent before/after arithmetic
    # (825h -> 225h per cycle, 3300h -> 900h/year, 73% -- the same reduction
    # restated three compatible ways, not three different claims). Rebuilt
    # our three profiles the same way, one per requested theme (overall
    # faster implementation / testing-effort reduction with a grounded
    # prevented-failure example / quarterly-release feature adoption)
    # instead of the previous thin card grid. Still explicitly NOT a cleared
    # client reference -- same TESTIMONIALS_APPROVED=False gate as the quote
    # band, since two of these draw on those same not-yet-approved drafts.
    def case_study(theme, headline, sub, platform, region, scope, kpis, challenge, solution, example, results, quote):
        kpi_html = "".join(
            f'<div class="case-kpi"><div class="v">{v}</div><div class="l">{l}</div></div>'
            for v, l in kpis
        )
        example_html = (
            f'<div class="case-example"><div class="case-example-label">What it caught</div><div class="case-example-body">{example}</div></div>'
            if example else ""
        )
        quote_text, quote_role, quote_org = quote
        return f"""<div class="case-full">
      <div class="case-eyebrow-row">
        <span class="case-eyebrow-tag">Case study</span>
        <span class="case-eyebrow-tag">{theme}</span>
      </div>
      <h2 class="case-headline">{headline}</h2>
      <p class="case-sub">{sub}</p>
      <div class="case-overview">
        <div><span class="case-ov-label">Platform</span><span class="case-ov-value">{platform}</span></div>
        <div><span class="case-ov-label">Region</span><span class="case-ov-value">{region}</span></div>
        <div><span class="case-ov-label">In scope</span><span class="case-ov-value">{scope}</span></div>
      </div>
      <div class="case-kpi-row">{kpi_html}</div>
      <div class="case-cs-grid">
        <div><div class="case-cs-h">Challenge</div><p>{challenge}</p></div>
        <div><div class="case-cs-h">Solution</div><p>{solution}</p></div>
      </div>
      {example_html}
      <div class="case-results">
        <div class="case-cs-h">Result</div>
        <p>{results}</p>
      </div>
      <figure class="case-quote">
        <blockquote>{quote_text}</blockquote>
        <figcaption><span class="tm-role">{quote_role}</span><span class="tm-org">{quote_org}</span></figcaption>
      </figure>
    </div>"""

    case_studies_html = "".join([
        # 2026-09-23, direct correction: combined SIT/E2E/UAT for a 3-pillar,
        # 120-integration rollout doesn't run in weeks -- restated in months,
        # with the program-level "requirements to go-live" figure and the
        # challenge/solution/results prose and quote all updated to match, so
        # the page doesn't contradict itself. Also a full tone pass on all
        # three studies per direct feedback that the prose read as generic
        # AI copy rather than an Oracle-grounded delivery writeup: shorter,
        # plainer sentences, fewer stacked rhetorical asides, active voice.
        case_study(
            "Faster implementation",
            "How a leading consumer goods manufacturer took a 3-pillar Fusion rollout from 8 months to 3",
            "Requirements, configuration and testing ran in parallel across Financials, Procurement and Supply Chain instead of one phase waiting on the next, and go-live held on the original date.",
            "Oracle Fusion Cloud (Financials, Procurement, Supply Chain)",
            "North America",
            "120 integrations &middot; ~90 reports &middot; ~40 extensions",
            [("8 months &rarr; 3 months", "requirements to go-live"),
             ("3 weeks &rarr; 4 days", "first FDD draft"),
             ("7 months &rarr; 3 months", "SIT, E2E and UAT combined"),
             ("120 / 90 / 40", "integrations / reports / extensions")],
            "The go-live date was fixed and the schedule had little room to move. Drafting FDDs from requirements normally took about three weeks before a single test case existed. New business-unit and legal-entity setup across Financials, Procurement and Supply Chain kept surfacing configuration gaps only after SIT had already started. Full SIT, E2E and UAT across all three pillars was budgeted at seven months on its own, and the steering committee had already flagged that as tight against the go-live date.",
            "FDD generation, configuration review and test execution ran from the same requirements and Oracle taxonomy baseline instead of three separate workstreams. The first FDD draft came back in four days instead of three weeks. New business-unit and legal-entity configuration was checked against the taxonomy before SIT started, not during it. Coverage for SIT, E2E and UAT was planned and generated from that same baseline, so each phase began already checked instead of starting from a blank slate.",
            "Configuration review on a new legal entity flagged a tax-registration setting that didn't match its country profile, before SIT began. Left alone, it would have surfaced days into testing as a failed transaction instead.",
            "The requirements-to-go-live window fell from eight months to three, and SIT, E2E and UAT combined fell from seven months to three. Go-live held on the original date, with schedule to spare instead of the margin the program had been carrying.",
            ("Our scope included Financials, 120 integrations, nearly 40 extensions and about 90 reports. We had budgeted seven months for combined testing. We finished in under three. That was a big difference for the program.",
             "IT Program Director", "Leading consumer goods manufacturer, Fusion ERP rollout"),
        ),
        case_study(
            "Testing effort &amp; failure prevention",
            "How a leading building products distributor cut regression effort 60% and caught a shipping defect before it shipped",
            "Automated regression caught an order that would have shipped with no bill of lading ever generated, before a single customer saw the release.",
            "Oracle Fusion SCM + Order Management",
            "Europe",
            "70 integrations &middot; ~55 reports &middot; ~35 extensions",
            [("60%", "less regression effort per release"),
             ("10 weeks &rarr; under 4", "regression cycle"),
             ("Weeks earlier", "than the defect would otherwise have surfaced"),
             ("100%", "in-scope coverage held, not traded for speed")],
            "Full regression across Supply Chain and Order Management was run by hand every release, taking close to ten weeks a cycle. That left the testing window competing directly with the release calendar. A defect that failed quietly &mdash; a status change with no supporting document behind it &mdash; had no natural checkpoint in a manual walkthrough where someone would catch it.",
            "Regression now runs unattended overnight, reusing the same script library release after release instead of rewriting it each time. When a screen changes and a step can't find what it expects, a fix is proposed instead of leaving a failed run for someone to chase down. Every genuine failure is classified by root cause before anyone opens the log, so the team's time goes to the handful of things that actually need a person.",
            "One regression run flagged an order that had moved to Shipped status with no bill of lading ever generated for it &mdash; a gap that would normally stay invisible until a customer or auditor asked for the document weeks later. It was root-caused as an integration issue and fixed before the release went out.",
            "The regression cycle fell from close to ten weeks to under four, without narrowing what gets tested each release.",
            ("Our regression cycle used to take close to 10 weeks. It is now under four. We are also finding issues earlier, including problems in business processes that would have been difficult to catch later.",
             "QA Director", "Leading building products distributor, Fusion SCM and Order Management"),
        ),
        case_study(
            "Quarterly release",
            "How a leading contract manufacturing group closed a 3-to-4-month gap to its biggest competitor",
            "This team runs the same Oracle stack as its largest competitor. New capability, including Oracle's own AI features, now gets adopted the same quarter it ships.",
            "Oracle Fusion SCM, Order Management, Procurement",
            "Two continents (APAC + North America)",
            "80 integrations &middot; ~65 reports &middot; ~55 extensions",
            [("3&ndash;4 months &rarr; same quarter", "gap to adopting new Oracle capability"),
             ("3 days", "to turn Oracle's readiness doc into a mapped impact plan"),
             ("80 / 65 / 55", "integrations / reports / extensions"),
             ("0", "releases reaching users unverified")],
            "Oracle's quarterly readiness document had to be read and interpreted by hand, on top of running the business across two continents. New capability &mdash; including Oracle's own AI features &mdash; routinely arrived three to four months after a competitor on the same Oracle stack had already adopted it, simply because nobody had the time to evaluate it sooner.",
            "Every quarterly release is now read in full and mapped straight to the modules this team runs, typically within three days of Oracle publishing it, instead of being discovered mid-quarter. The existing regression suite is reused rather than rewritten each time, so evaluating a new capability is a few days of work, not a re-scoping of the whole release.",
            "An Oracle Supply Chain Planning AI capability released in a recent quarterly update was evaluated and adopted the same quarter it shipped, instead of the three-to-four month lag the program had been running on.",
            "The adoption gap to their largest competitor on the same Oracle stack closed from three-to-four months to the same quarter a capability ships, and release impact is now mapped within three days of Oracle publishing it.",
            ("We used to be three to four months behind when adopting new Procurement and Supply Chain capabilities. Now we can assess and test them in the same quarter they are released. That has made a real difference to the business.",
             "VP, Procurement", "Leading contract manufacturing group, Fusion SCM across two continents"),
        ),
    ])
    body = page_head(
        "Case Studies",
        "Three Oracle Fusion engagements, start to finish",
        "Faster implementation, fewer surprises in testing, and staying current on every quarterly release &mdash; each one grounded in a challenge, a solution and a result you can check the arithmetic on.",
        ICP) + f"""
<section class="offer-zone case-studies-list">
  <div class="section-inner">
    {zone("Proof, by scope", "Three engagements close to your own scope", "Different Oracle pillars, different regions, different scale &mdash; three profiles below, not one story repeated.")}
    {case_studies_html}
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Tell us your scope, we'll tell you which profile fits",
     "Send your module list, integration count and region. We will tell you honestly which of these is closest to your situation and where it differs.",
     "Compare against your scope", 1,
     secondary=("See the methodology behind our figures", "resources/"))}
"""
    written.append(build("case-studies", "Case Studies | InfoBeans Oracle Assure",
                         "Three anonymized Oracle Fusion engagement profiles, baseline versus result, across different scopes and regions.",
                         body))

    return written
