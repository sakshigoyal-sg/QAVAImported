#!/usr/bin/env python3
"""
SIDE PAGE, not part of the live site build.

Generates static/marketing/oracle-ai-site/variant-e/index.html -- the real
hub page, restructured in two passes:

1. "The product" section (id="product") redesigned as a tabbed solution
   switcher (a row of pill tabs above one big color-coded panel: copy + CTA
   on the left, a browser-chrome-framed screenshot on the right) instead of
   four stacked alternating rows. Visual PATTERN only -- no Panaya/Opkey
   logos, mascots, or screenshots are used anywhere here; every screen
   inside the browser-chrome frame is this site's own existing illustrative
   or real product image, with the same honesty captions the live hub
   already uses.
2. A lifecycle-arc diagram (`lifecycle_hero_html()`, ported from an
   imported Claude Design canvas -- see that function's own comment), a
   bold dark (var(--charcoal)) standout section between "The problem" and
   "The product" -- moved there from directly above "Client feedback" per
   direct feedback ("move lifecycle above the product"); testimonials
   itself lives just before the closing CTA band now. The top hero
   (headline/subhead only, no eyebrow -- also removed per direct feedback)
   carries a lead-capture row (email + "Talk to an expert") instead of the
   original two-button CTA.

Page order top to bottom: hero -> "The problem" (challenge grid) ->
lifecycle-arc diagram -> "The product" (tabs) -> proof -> security teaser
-> stats band -> "Client feedback" (testimonials) -> closing CTA.

Never run by build_site.py's own __main__ block and never linked from
nav/footer/sitemap. Reuses build_site.py's real chrome/helpers (head/nav/
footer/zone/testimonials/proof/security_teaser/cta/build) UNMODIFIED via
depth=1, and pages.py's pure helpers (challenge_grid/implementation_dashboard)
UNMODIFIED. Every section not called out above is copied verbatim from
pages.py's real hub content (build_all()'s `hub = f\"\"\"...\"\"\"` block)
with only the relative-path depth adjusted (1 here vs 0 on the real hub,
since this page lives one folder deeper). Nothing in build_site.py or
pages.py needs to change for this file to work.

Run by hand: `python3 build_variant_e.py`. View at
/marketing/oracle-ai-site/variant-e/. Delete once a decision is made.
"""
import math
import build_site as g
import pages as _pages

VARIANT_CSS_VERSION = "20260923-e1"

# ── Lifecycle-arc hero, ported from an imported Claude Design canvas
# ("Oracle Assure Platform.dc.html", option "1a · Full lifecycle arc") --
# requested directly: "use this to build inside our home page ... redesign
# the homepage based on this." That doc renders through a live templating
# runtime (sc-for/{{ }} bindings + a DCLogic component computing hover
# state) which this static site has no use for; ported here is only the
# GEOMETRY (the DCLogic component's renderVals() math, reproduced exactly:
# same cx/cy/Ro/Ri/Rt/r1/r2 constants and angle formulas) plus the content
# (stage names, AI verbs, ecosystem cards), rendered as plain static SVG +
# vanilla-JS hover instead of the runtime's live template bindings.
#
# The source doc's own copy names the product "InfoBeans Oracle Assure"
# (eyebrow + the circle's center wordmark, split "Oracle"/"Assure" across
# two lines) -- kept verbatim now that build_site.py's PRODUCT constant is
# itself "Oracle Assure" (renamed from CLAREO sitewide, direct request), so
# this component's copy and the rest of the page finally agree.
#
# Placement history, all per direct feedback: v1 landed at the very top of
# the page as a full hero replacement -> moved lower, directly above
# "Client feedback" (testimonials moved to just before the closing CTA
# band) -> current: moved again, now directly above "The product" (right
# after "The problem"), since it reads more like a capability overview than
# a testimonials lead-in. The original plain-text hero (headline/subhead/
# lead-capture form, no diagram) stays at the top of the page throughout.
_HERO_CX, _HERO_CY = 600, 560
_HERO_RO, _HERO_RI, _HERO_RT = 490, 290, 388
_HERO_R1, _HERO_R2 = 205, 282

_LIFECYCLE_STAGES = [
    ("IMPLEMENT", ["FDD", "Configuration", "Process", "Readiness"]),
    ("TEST", ["SIT", "E2E", "UAT", "Regression", "Automation"]),
    ("RELEASE", ["Impact analysis", "Update validation", "Release readiness"]),
    ("ADOPT", ["What's new", "Feature discovery", "AI adoption"]),
    ("ASSURE", ["Continuous validation", "Monitoring", "RCA", "Evidence"]),
]
# One color per stage, v4: v1 (flat white wedges) read as dull, v2 (full
# charcoal section) was rejected as "that black background", v3 (5 unrelated
# brand-token hues -- charcoal/red/amber/purple/green) was rejected as a
# jarring "multicolor setup" against a stark white backdrop circle. v4 is a
# 5-step gradient sweep between this site's own two dominant colors
# (--charcoal -> --red, the only two colors the rest of the page actually
# uses prominently) instead of unrelated hues -- bold and standout without
# reading as a random rainbow. Values are a literal linear RGB interpolation
# between var(--charcoal) (#2f2f39) and var(--red) (#ea1b3d); not new brand
# colors, just in-between steps of the two that already are. The white
# backdrop circle is gone outright (see lifecycle_hero_html()) -- wedges sit
# directly on the section's own cream background instead.
_LIFECYCLE_COLORS = ["#2f2f39", "#5e2a3a", "#8c253b", "#bb203c", "#ea1b3d"]
_LIFECYCLE_VERBS = ["Analyze", "Generate", "Recommend", "Execute", "Diagnose", "Validate"]
_LIFECYCLE_ECO = [
    ("ORACLE FUSION CLOUD", "Applications", ["ERP", "HCM", "SCM", "EPM", "CX"]),
    ("CONNECTS WITH", "Integrations", ["Jira", "Azure DevOps", "ServiceNow", "Power BI", "Microsoft Teams"]),
    ("EXTEND", "Open API &middot; MCP", ["REST APIs", "MCP server", "Webhooks"]),
]


def _hero_pt(r, a):
    rad = math.radians(a)
    return _HERO_CX + r * math.cos(rad), _HERO_CY - r * math.sin(rad)


def _f(n):
    return f"{n:.1f}"


# Label/verb overlay divs are positioned as % of the 1200x560 viewBox, not
# raw px -- the SVG scales responsively with its container (width:100%,
# aspect-ratio locked), but a px-positioned sibling div does not scale with
# it, so at any width other than exactly 1200px the overlays drift off their
# wedges. Caught live: at ~800px wide, "TEST"'s label sat on top of the
# center wordmark instead of over its own wedge.
def _pct_x(x):
    return f"{x / 1200 * 100:.2f}%"


def _pct_y(y):
    return f"{y / 560 * 100:.2f}%"


def lifecycle_hero_html():
    wedges, labels = [], []
    for i, (title, items) in enumerate(_LIFECYCLE_STAGES):
        a0, a1 = 180 - i * 36, 180 - i * 36 - 36
        am = a0 - 18
        o0x, o0y = _hero_pt(_HERO_RO, a0)
        o1x, o1y = _hero_pt(_HERO_RO, a1)
        i1x, i1y = _hero_pt(_HERO_RI, a1)
        i0x, i0y = _hero_pt(_HERO_RI, a0)
        d = (f"M{_f(o0x)},{_f(o0y)} A{_HERO_RO},{_HERO_RO} 0 0 1 {_f(o1x)},{_f(o1y)} "
             f"L{_f(i1x)},{_f(i1y)} A{_HERO_RI},{_HERO_RI} 0 0 0 {_f(i0x)},{_f(i0y)} Z")
        wedges.append(f'<path d="{d}" class="vE-hero-wedge vE-hero-wedge-{i}" data-i="{i}" stroke="var(--white)" stroke-width="10" stroke-linejoin="round" />')
        lx, ly = _hero_pt(_HERO_RT, am)
        items_html = "".join(f'<div class="vE-hero-wedge-item">{t}</div>' for t in items)
        labels.append(f"""<div class="vE-hero-wedge-label" data-i="{i}" style="left:{_pct_x(lx)};top:{_pct_y(ly)}">
      <div class="vE-hero-wedge-title">{title}</div>
      <div class="vE-hero-wedge-items">{items_html}</div>
    </div>""")

    rm = (_HERO_R1 + _HERO_R2) / 2
    verbs = []
    for k, v in enumerate(_LIFECYCLE_VERBS):
        a = 180 - (k + 0.5) * 30
        vx, vy = _hero_pt(rm, a)
        rot = 90 - a
        verbs.append(f'<div class="vE-hero-verb" style="left:{_pct_x(vx)};top:{_pct_y(vy)};transform:translate(-50%,-50%) rotate({_f(rot)}deg)">{v}</div>')

    ring_d = (f"M{_HERO_CX - _HERO_R2},{_HERO_CY} A{_HERO_R2},{_HERO_R2} 0 0 1 {_HERO_CX + _HERO_R2},{_HERO_CY} "
              f"L{_HERO_CX + _HERO_R1},{_HERO_CY} A{_HERO_R1},{_HERO_R1} 0 0 0 {_HERO_CX - _HERO_R1},{_HERO_CY} Z")

    eco_cards = "".join(f"""<div class="vE-hero-eco-card">
      <div class="vE-hero-eco-label">{label}</div>
      <div class="vE-hero-eco-title">{title}</div>
      <div class="vE-hero-eco-items">{"".join(f'<span>{t}</span>' for t in items)}</div>
    </div>""" for label, title, items in _LIFECYCLE_ECO)

    return f"""<section class="vE-hero-lifecycle" id="lifecycle">
  <div class="vE-hero-inner">
    <div class="vE-hero-eyebrow">InfoBeans Oracle Assure</div>
    <h2 class="vE-hero-title">One connected lifecycle, five stages</h2>
    <p class="vE-hero-sub">Implement, test, release, adopt and assure &mdash; one platform, one Oracle Fusion context, AI working across every stage.</p>

    <div class="vE-hero-diagram">
      <svg viewBox="0 0 1200 560" class="vE-hero-svg" role="img" aria-label="The InfoBeans Oracle Assure lifecycle: implement, test, release, adopt, assure">
        {"".join(wedges)}
        <path d="{ring_d}" fill="var(--red)" />
        <circle cx="{_HERO_CX}" cy="{_HERO_CY}" r="196" fill="var(--white)" />
        <text x="{_HERO_CX}" y="432" text-anchor="middle" class="vE-hero-center-tag">INFOBEANS</text>
        <text x="{_HERO_CX}" y="480" text-anchor="middle" class="vE-hero-center-word">Oracle</text>
        <text x="{_HERO_CX}" y="524" text-anchor="middle" class="vE-hero-center-word">Assure</text>
      </svg>
      {"".join(labels)}
      {"".join(verbs)}
    </div>

    <div class="vE-hero-ai-strip">
      <span>AI intelligence across every stage</span>
      <span class="vE-hero-ai-div"></span>
      <span class="vE-hero-ai-verbs">{" &middot; ".join(_LIFECYCLE_VERBS)}</span>
    </div>

    <div class="vE-hero-eco-grid">{eco_cards}</div>

    <p class="vE-hero-close">From implementation to every Oracle Fusion update &mdash; AI&#8209;assisted assurance with human governance.</p>
  </div>
</section>"""

# ── The four solutions, copied verbatim (title/desc/stat/media/caption) from
# pages.py's hub_feature_rows (build_all(), lines ~307-349) -- restructured
# into plain dicts for the tab/panel markup below instead of feature_row()'s
# stacked layout. Implementation Assurance keeps the real hub's conceptual
# dashboard diagram instead of a screenshot, same as the real hub.
#
# Stage list expanded 4 -> 6 per direct request, modeled on a client's own
# phase table (Requirements / Build & CRP / Data Migration / SIT / UAT /
# Go-Live). Numbers/status are illustrative -- explicit liberty was given to
# adjust them. One tweak beyond wording: the source table paired "Data
# Migration: Mock 2 of 3" with "SIT: 61% executed", which can't both be true
# in a single sequential read (SIT needs migrated data to run against) --
# bumped to "Mock 3 of 3 complete" so the stage sequence stays internally
# consistent (3 stages done, SIT active, UAT/Go-Live upcoming) rather than
# silently keeping a contradiction. site.css's `.impl-dash-stages` is
# hardcoded to a 4-column grid (only consumer today is the real hub's
# 4-stage version) -- overridden to 6 stages via a `.vE-panel`-scoped rule
# in VARIANT_STYLE below rather than touching site.css itself.
_IMPL_DASHBOARD_HTML = _pages.implementation_dashboard(
    "Fusion SCM &amp; Procurement &mdash; Wave 2",
    "On track",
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

SOLUTIONS = [
    dict(
        key="c1", tab="Implementation Assurance",
        eyebrow="Implementation Assurance",
        title="One connected platform across your whole implementation",
        desc="Requirements, configuration, testing and estimation read from the same Oracle taxonomy and hand off to each other automatically, instead of living in four disconnected tools and spreadsheets.",
        stat=None, diagram=_IMPL_DASHBOARD_HTML, media=None,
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


def product_tabs_html(depth):
    r = g.rel(depth)
    tabs = "".join(
        f'<button type="button" class="vE-tab{" is-active" if i == 0 else ""}" data-target="vE-panel-{i}">{s["tab"]}</button>'
        for i, s in enumerate(SOLUTIONS)
    )
    panels = []
    for i, s in enumerate(SOLUTIONS):
        stat_html = (
            f'<div class="vE-panel-stat"><b>{s["stat"][0]}</b><span>{s["stat"][1]}</span></div>'
            if s["stat"] else ""
        )
        if s["diagram"]:
            media_inner, body_cls = s["diagram"], "vE-browser-body"
        else:
            media_inner = f'<img src="{r}{s["media"]}" alt="{s["title"]}" loading="lazy" />'
            body_cls = "vE-browser-body vE-browser-body-img"
        panels.append(f"""<div class="vE-panel vE-panel-{s['key']}{' is-active' if i == 0 else ''}" id="vE-panel-{i}" role="tabpanel">
      <div class="vE-panel-text">
        <div class="vE-panel-eyebrow">{s['eyebrow']}</div>
        <h3 class="vE-panel-title">{s['title']}</h3>
        <p class="vE-panel-desc">{s['desc']}</p>
        {stat_html}
        <a class="vE-panel-cta" href="{r}{s['href']}">Explore this solution &rarr;</a>
      </div>
      <div class="vE-panel-media">
        <div class="vE-browser-chrome">
          <div class="vE-browser-bar"><span></span><span></span><span></span></div>
          <div class="{body_cls}">{media_inner}</div>
        </div>
        <div class="vE-panel-cap">{s['media_cap']}</div>
      </div>
    </div>""")
    return f'<div class="vE-tabs" role="tablist">{tabs}</div>\n    <div class="vE-panels">{"".join(panels)}</div>'


VARIANT_STYLE = """<style>
  /* Hero lead-capture row, replacing the old two-button CTA -- an email
     field + one primary action, matching .hero-min-actions' own layout
     rhythm (flex, centered, gap:14px, margin-top:32px). No local backend
     exists to receive this on this static site, same as every other CTA
     here (cta()'s own href goes to the real https://infobeans.ai/contact)
     -- a plain GET form to that same real endpoint, honest about not
     silently "capturing" an email with nowhere for it to go. */
  .vE-lead-form { display:flex; flex-wrap:wrap; justify-content:center; gap:12px; margin-top:32px; }
  .vE-lead-input {
    font-family:inherit; font-size:15px; color:var(--text); background:var(--pure-white);
    border:1px solid var(--border); border-radius:var(--radius); padding:15px 18px; width:280px; max-width:100%;
  }
  .vE-lead-input:focus { outline:none; border-color:var(--red); }
  .vE-lead-submit { padding:15px 28px; font-size:15px; font-weight:500; box-shadow:0 10px 24px rgba(234,27,61,.22); }
  .vE-lead-secondary {
    display:inline-block; margin-top:18px; font-size:13.5px; font-weight:500; color:var(--text-2);
    text-decoration:none;
  }
  .vE-lead-secondary:hover { color:var(--red); text-decoration:none; }
  @media (max-width:480px) { .vE-lead-input { width:100%; } .vE-lead-submit { width:100%; justify-content:center; } }

  .vE-tabs { display:grid; grid-template-columns:repeat(4, 1fr); gap:10px; margin:0 0 28px; }
  .vE-tab {
    font-family:inherit; font-size:13.5px; font-weight:500; color:var(--text-2); text-align:center;
    background:var(--pure-white); border:1px solid var(--border); border-radius:var(--radius-md);
    padding:13px 16px; cursor:pointer; transition:border-color .15s ease,color .15s ease,background .15s ease;
  }
  .vE-tab:hover { border-color:var(--red); color:var(--text); }
  .vE-tab.is-active { background:var(--charcoal); border-color:var(--charcoal); color:#fff; }
  @media (max-width:760px) { .vE-tabs { grid-template-columns:repeat(2, 1fr); } }
  @media (max-width:480px) { .vE-tabs { grid-template-columns:1fr; } }

  /* Flat brand colors, not gradients -- this site uses solid color blocks
     everywhere else (proof/cta/tm bands, challenge cards); a gradient card
     here was the one thing on the page that looked like a generic templated
     "AI product" panel instead of this site's own sharper, flatter language. */
  .vE-panels { position:relative; }
  .vE-panel {
    display:none; grid-template-columns: 1fr 1.15fr; gap:48px; align-items:center;
    border-radius:var(--radius-md); padding:48px clamp(28px,4vw,56px); color:#fff; overflow:hidden;
  }
  .vE-panel.is-active { display:grid; }
  .vE-panel-c1 { background:var(--charcoal); }
  .vE-panel-c2 { background:var(--red-dark); }
  .vE-panel-c3 { background:var(--amber); }
  .vE-panel-c4 { background:var(--purple); }

  .vE-panel-eyebrow { font-size:12.5px; font-weight:600; letter-spacing:.06em; text-transform:uppercase; opacity:.75; margin-bottom:14px; }
  .vE-panel-title { font-size:clamp(21px,2.4vw,28px); font-weight:600; line-height:1.25; letter-spacing:-.01em; margin-bottom:14px; }
  .vE-panel-desc { font-size:14.5px; font-weight:300; line-height:1.7; color:rgba(255,255,255,.85); margin-bottom:20px; max-width:440px; }
  .vE-panel-stat { margin-bottom:22px; }
  .vE-panel-stat b { display:block; font-size:30px; font-weight:700; line-height:1; }
  .vE-panel-stat span { font-size:12.5px; color:rgba(255,255,255,.7); }
  .vE-panel-cta {
    display:inline-flex; align-items:center; gap:8px; font-size:13.5px; font-weight:600;
    color:var(--charcoal); background:#fff; border-radius:var(--radius); padding:12px 22px;
    text-decoration:none; transition:opacity .15s ease;
  }
  .vE-panel-cta:hover { opacity:.85; }

  .vE-panel-media { min-width:0; }
  .vE-browser-chrome { background:#fff; border-radius:var(--radius-md); overflow:hidden; box-shadow:0 20px 50px rgba(0,0,0,.28); }
  .vE-browser-bar { display:flex; gap:6px; padding:10px 14px; background:#e9e9ee; border-bottom:1px solid var(--border); }
  .vE-browser-bar span { width:10px; height:10px; border-radius:50%; background:#c8c8d2; display:inline-block; }
  .vE-browser-body-img { line-height:0; }
  .vE-browser-body-img img { display:block; width:100%; height:auto; }
  .vE-browser-body:not(.vE-browser-body-img) { padding:20px; }

  /* site.css's .impl-dash-stages is hardcoded repeat(4, 1fr) -- the real
     hub's only consumer has 4 stages. Scoped override for this variant's
     6-stage version instead of editing the shared file. 3 columns x 2 rows
     reads better at this panel's rendered width than 6 columns crammed into
     one row; the connector line before each row's first tile is suppressed
     the same way site.css already suppresses it for the true first tile. */
  .vE-panel .impl-dash-stages { grid-template-columns:repeat(3, 1fr); row-gap:26px; }
  .vE-panel .impl-dash-stage:nth-child(3n+1)::before { display:none; }
  @media (max-width:560px) {
    .vE-panel .impl-dash-stages { grid-template-columns:repeat(2, 1fr); row-gap:24px; }
    .vE-panel .impl-dash-stage::before { display:none; }
  }
  .vE-panel-cap { font-size:11.5px; color:rgba(255,255,255,.65); margin-top:12px; line-height:1.5; }

  @media (max-width: 860px) {
    .vE-panel { grid-template-columns:1fr; padding:32px 24px; }
    .vE-panel-desc { max-width:none; }
  }

  /* The real hub's `.hub-product` deliberately has padding-bottom:0 (see
     site.css) -- correct for the old plain-text stacked rows, but this
     panel is a large solid color block that needs its own breathing room
     before the testimonials band's border-top separator right after it.
     `.hub-product.vE-product` (3 classes) outranks that rule on
     specificity without needing !important. */
  section.offer-zone.hub-product.vE-product { padding-bottom: 56px; }

  /* ── Lifecycle-arc hero (ported from the imported Claude Design canvas) ──
     v1: plain white wedges on this site's own light cream tokens -- read
     as dull. v2: full-section charcoal invert -- rejected ("dont use that
     black background"). v3: 5 unrelated brand-token hues (charcoal/red/
     amber/purple/green) on a white backdrop circle -- rejected as a
     jarring "multicolor setup" and "the white background". v4: background
     matched --gray-bg, the exact same shade as "The problem" section
     directly above it -- with no visible seam between them, the two read
     as one undifferentiated block ("both colors are same"). v5 (current):
     section background is --white instead (this site's other light
     token, distinct from --gray-bg -- the same alternation "The problem"
     -> "The product" already uses elsewhere on this page), restoring a
     visible section break; the backdrop-circle-free wedge gradient
     (charcoal -> red, see _LIFECYCLE_COLORS) is unchanged from v4. */
  .vE-hero-lifecycle { background:var(--white); padding:64px 24px 56px; }
  .vE-hero-inner { max-width:1200px; margin:0 auto; display:flex; flex-direction:column; align-items:center; text-align:center; }
  .vE-hero-eyebrow { font-size:11px; font-weight:700; letter-spacing:2px; text-transform:uppercase; color:var(--red); }
  .vE-hero-title { margin:12px 0 0; font-size:clamp(28px,4vw,36px); font-weight:500; letter-spacing:-1px; line-height:1.2; color:var(--charcoal); max-width:760px; }
  .vE-hero-sub { margin:16px 0 0; font-size:15px; font-weight:300; line-height:1.7; color:var(--text-2); max-width:640px; }

  .vE-hero-diagram { position:relative; width:100%; max-width:1200px; aspect-ratio:1200/560; margin-top:44px; }
  .vE-hero-svg { display:block; width:100%; height:100%; }
  .vE-hero-wedge { cursor:pointer; transition:filter .12s ease; }
  .vE-hero-wedge:hover, .vE-hero-wedge.is-active { filter:brightness(1.12); }
  .vE-hero-wedge-0 { fill:var(--charcoal); }
  .vE-hero-wedge-1 { fill:#5e2a3a; }
  .vE-hero-wedge-2 { fill:#8c253b; }
  .vE-hero-wedge-3 { fill:#bb203c; }
  .vE-hero-wedge-4 { fill:var(--red); }
  .vE-hero-center-tag { font:700 11px 'Lexend',sans-serif; letter-spacing:2px; fill:var(--red); }
  .vE-hero-center-word { font:700 34px 'Lexend',sans-serif; letter-spacing:-1px; fill:var(--charcoal); }
  .vE-hero-wedge-label {
    position:absolute; transform:translate(-50%,-50%); display:flex; flex-direction:column; gap:6px;
    align-items:center; text-align:center; pointer-events:none; width:15%; min-width:100px; max-width:180px;
  }
  .vE-hero-wedge-title { font-size:13px; font-weight:700; letter-spacing:2px; color:var(--pure-white); text-shadow:0 1px 3px rgba(0,0,0,.25); }
  .vE-hero-wedge-items { font-size:12px; font-weight:400; line-height:1.5; color:rgba(255,255,255,.88); text-shadow:0 1px 3px rgba(0,0,0,.25); }
  .vE-hero-verb {
    position:absolute; font-size:13px; font-weight:600; letter-spacing:1px; color:var(--pure-white);
    white-space:nowrap; pointer-events:none;
  }

  .vE-hero-ai-strip {
    width:100%; max-width:1080px; margin-top:20px; background:var(--charcoal); border-radius:var(--radius-md);
    padding:22px 32px; display:flex; align-items:center; justify-content:center; gap:20px; flex-wrap:wrap;
    color:var(--pure-white); font-size:15px;
  }
  .vE-hero-ai-strip > span:first-child { font-weight:600; letter-spacing:-.25px; }
  .vE-hero-ai-div { width:1px; height:20px; background:var(--text-2); }
  .vE-hero-ai-verbs { font-weight:300; }

  .vE-hero-eco-grid { width:100%; max-width:1080px; display:grid; grid-template-columns:repeat(3,1fr); gap:20px; margin-top:20px; }
  .vE-hero-eco-card { background:var(--pure-white); border:1px solid var(--border); border-radius:var(--radius-md); padding:20px; text-align:left; }
  .vE-hero-eco-label { font-size:10.5px; font-weight:700; letter-spacing:2px; color:var(--text-2); }
  .vE-hero-eco-title { margin-top:4px; font-size:17px; font-weight:600; letter-spacing:-.25px; color:var(--charcoal); }
  .vE-hero-eco-items { margin-top:14px; display:flex; flex-wrap:wrap; gap:8px; }
  .vE-hero-eco-items span { font-size:12px; font-weight:500; color:var(--charcoal); background:var(--border-soft); border:1px solid var(--border); border-radius:var(--radius); padding:5px 9px; }

  .vE-hero-close { margin:22px 0 0; font-size:13px; color:var(--text-2); max-width:640px; }

  @media (max-width:900px) {
    .vE-hero-eco-grid { grid-template-columns:1fr; }
    .vE-hero-wedge-label { width:26%; min-width:70px; }
    .vE-hero-wedge-items { display:none; }
    .vE-hero-wedge-title { font-size:11px; letter-spacing:1px; }
    .vE-hero-verb { font-size:11px; }
  }
  @media (max-width:640px) {
    .vE-hero-diagram { aspect-ratio:1200/720; }
  }
</style>
<script>
(function(){
  document.addEventListener("DOMContentLoaded", function(){
    document.querySelectorAll(".vE-tabs").forEach(function(tabs){
      var panels = tabs.nextElementSibling;
      tabs.addEventListener("click", function(e){
        var btn = e.target.closest(".vE-tab");
        if (!btn) return;
        tabs.querySelectorAll(".vE-tab").forEach(function(t){ t.classList.remove("is-active"); });
        btn.classList.add("is-active");
        var targetId = btn.getAttribute("data-target");
        panels.querySelectorAll(".vE-panel").forEach(function(p){ p.classList.toggle("is-active", p.id === targetId); });
      });
    });

    document.querySelectorAll(".vE-hero-diagram").forEach(function(diagram){
      function setActive(i){
        diagram.querySelectorAll(".vE-hero-wedge, .vE-hero-wedge-label").forEach(function(el){
          el.classList.toggle("is-active", el.getAttribute("data-i") === String(i));
        });
      }
      diagram.querySelectorAll("[data-i]").forEach(function(el){
        var i = el.getAttribute("data-i");
        el.addEventListener("mouseenter", function(){ setActive(i); });
        el.addEventListener("mouseleave", function(){ setActive(-1); });
      });
    });
  });
})();
</script>"""


def main():
    zone, testimonials, proof = g.zone, g.testimonials, g.proof
    security_teaser, cta = g.security_teaser, g.cta
    challenge_grid = _pages.challenge_grid

    # Verbatim copy of build_all()'s HUB_CHALLENGES (pages.py lines ~285-298).
    HUB_CHALLENGES = [
        ("warning", "Quarterly updates you can't skim",
         "An estimated 300+ documented changes in Oracle's 26C alone, across Financials, SCM and HCM before Procurement, Projects or Manufacturing are even counted. Read every readiness document by hand and you're doing this every quarter, indefinitely."),
        ("link", "Integrations, one patch from breaking",
         "A typical Fusion implementation runs around two dozen real integration touchpoints. One release changes an API shape and you find out when the integration fails, not before."),
        ("check", "Configuration that drifts between exports, not environments",
         "Nobody keeps two workbook versions side by side by hand. A gap between what was reviewed and what shipped usually surfaces in testing, if it surfaces at all."),
        ("ripple", "Every &ldquo;small&rdquo; change ripples further than expected",
         "A new approval rule or a changed ledger segment touches more downstream tests than whoever made the change usually realizes at the time."),
        ("eye", "Documentation that's accurate on the day it's written",
         "Requirements, FDDs and test cases drift out of sync as scope changes, unless something keeps the link between them alive on its own."),
        ("dollar", "A real client's real number, not a projection",
         "One client's actual annual Fusion testing budget swing, tooling included, once two of their own people started running what used to need a much bigger team."),
    ]

    depth = 1
    r = g.rel(depth)

    hub = f"""{VARIANT_STYLE}
<section class="hero-section hero-min">
  <div class="hero-min-inner">
    <h1 class="hero-title hero-title-fit">From requirements to go&#8209;live&nbsp;to <strong>every release after it</strong></h1>
    <p class="hub-sub">One platform for your whole Oracle Fusion program &mdash; requirements, FDDs, configuration and testing through go&#8209;live, then every quarterly release after it, without starting over each time.</p>
    <form class="vE-lead-form" action="https://infobeans.ai/contact" method="get">
      <input type="email" name="email" class="vE-lead-input" placeholder="Work email" required />
      <button type="submit" class="btn btn-red vE-lead-submit">Talk to an expert</button>
    </form>
    <a href="#lifecycle" class="vE-lead-secondary">See Oracle Assure in action &darr;</a>
  </div>
</section>

<section class="offer-zone hub-challenge" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("The problem", "Oracle Fusion doesn't stop changing after go-live", "From brittle scripts to configuration drift &mdash; these aren't edge cases. They're the ordinary weekly shape of running Fusion.")}
    {challenge_grid(HUB_CHALLENGES)}
    <p class="prose" style="margin-top:18px"><a href="{r}release-advisory/" class="inline-link">Read our 26C Release Advisory &rarr;</a></p>
  </div>
</section>

{lifecycle_hero_html()}

<section class="offer-zone hub-product vE-product" id="product">
  <div class="section-inner">
    {zone("The product", "One platform, connected end to end", "Execution progress, release impact and FDD generation, shown against the actual product where one exists.")}
    {product_tabs_html(depth)}
  </div>
</section>

{proof(depth)}
{security_teaser(depth)}

<section class="stats-band">
  <div class="stats-inner">
    <div><div class="stat-num">1,077</div><div class="stat-label">Oracle L3 process areas covered</div></div>
    <div><div class="stat-num">125</div><div class="stat-label">Oracle Fusion modules mapped</div></div>
    <div><div class="stat-num">438</div><div class="stat-label">test cases already in our Oracle Fusion knowledge base</div></div>
  </div>
  <div class="stats-note">Counted directly from the platform's own taxonomy, module registry and knowledge base. These are coverage figures, not outcome claims.</div>
</section>

{testimonials(depth, exclude_tag="security")}

{cta("Bring us your next Oracle Fusion milestone",
     "A release, a go-live, or a stack of requirements to turn into an FDD. We'll show you what we'd actually do with it, on a call, inside a week.",
     "Book a working session", depth,
     secondary=("See a sample FDD first", "resources/"))}
"""
    out = g.build(
        "variant-e",
        "Oracle Fusion Assurance, End to End | InfoBeans Oracle Assure",
        "One platform for the whole Oracle Fusion program: requirements, FDD generation, configuration review, testing and quarterly release validation, built by InfoBeans.",
        hub, depth=depth, active="",
    )
    print("wrote", out)


if __name__ == "__main__":
    main()
