#!/usr/bin/env python3
"""
Builds the multi-page QAVA marketing site into this folder.

Why a builder rather than eight hand-written files: the nav, the footer, the
social-proof block and the security cross-link have to be identical on every
page. Eight copies of that chrome drift within a week. Edit here, run
`python3 build_site.py`, and every page stays in step.

Output is plain static HTML. FastAPI already mounts static/ with html=True,
so `<folder>/index.html` is served at `/marketing/oracle-ai-site/<folder>/`.
"""
import os
import re

# Cache-bust for assets/site.css. StaticFiles serves it with no
# Cache-Control header, so a browser that loaded an earlier version can keep
# it indefinitely with no revalidation -- confirmed live (2026-09-18): a CSS
# fix that was 100% correct on disk was still invisible in a normal page
# load, including a brand-new tab, because the browser's shared cache (not
# per-tab) had the old assets/site.css cached from earlier in the session.
# Bump this string any time site.css changes.
CSS_VERSION = "20261203b"

HERE = os.path.dirname(os.path.abspath(__file__))

# ── Site map, regrouped 2026-09-22 ────────────────────────────────────────────
# Was six flat top-level links (Implementation, Fusion Testing, Release
# Validation, FDD Generation, ROI Analysis, Approach) plus Sign In and Talk to
# us. Explicit request: group what can be grouped rather than exposing every
# page as a peer. Still Oracle Assure branding -- this is a structural regroup,
# unrelated to the InfoBeansAI rename attempted and reverted earlier the
# same day.
#
# Same-day follow-up request: ROI Analysis is a calculator, not a delivery
# phase, so it moved out of Solutions into Resources (a tool, alongside the
# other supporting material); Competitive Positioning got its own page
# (split out of Approach) and a home in Resources too, as an evaluation aid.
# Solutions is now exactly the four phase pages.
#
# `NAV_GROUPS`: list of (group_label, [(slug, label, description), ...]).
# `NAV_SINGLES`: top-level links that are not a group.
# Every slug here is an existing built page -- no new page, no dead link.
NAV_GROUPS = [
    ("Solutions", [
        ("implementation", "Implementation Assurance",
         "Requirements, FDD, configuration and test coverage through to go live."),
        ("fusion-testing", "Fusion Testing",
         "Unattended SIT, E2E and UAT with self healing execution."),
        ("release-validation", "Quarterly Release Validation",
         "Every Oracle release read and mapped to the modules you run."),
        ("fdd-generation", "FDD Generation",
         "Requirements in, a structured first draft out, fully traceable."),
    ]),
    ("Resources", [
        ("case-studies", "Case Studies",
         "Seven engagements with the baseline, the work and the result."),
        # ROI Analysis hidden from nav/footer/sitemap (2026-11-27); the page is
        # still built at roi-analysis/ but nothing links to it.
        # The footer's Resources column is built from this list, so the header dropdown and the footer can never disagree.
        ("release-advisory-26d", "26D Release Advisory",
         "What Oracle's 26D release changes, read and mapped to the modules you run."),
        ("comparison", "Competitive Positioning",
         "Where this sits next to record and playback tools and test management platforms."),
    ]),
]
NAV_SINGLES = [("security", "Security"), ("approach", "Approach")]

# Product name used in the nav badge and every <title>. Was "Oracle AI" —
# changed because it put the site's most AI-forward words on every page, which
# is exactly what the copy pass below is moving away from. One constant, so
# reverting is a one-line change.
PRODUCT = "QAVA"

# ── Line icons ────────────────────────────────────────────────────────────────
# The site's icon rule (direct feedback, 2026-09-25): line only, never a
# filled glyph. Every icon here is a 24x24 stroke-only path set with
# fill="none" at the root -- no <path> inside overrides that with a fill.
# Shared by build_site.py's own chrome (proof band, security teaser) and
# pages.py (passed through as g["LINE_ICONS"]), so both draw from one set.
def _li(paths):
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths + '</svg>')


LINE_ICONS = {
    "briefcase": _li('<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M3 13h18"/>'),
    "pulse": _li('<path d="M3 12h4l3-8 4 16 3-8h4"/>'),
    "target": _li('<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>'),
    "shield": _li('<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>'),
    "doc": _li('<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>'),
    "sliders": _li('<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'),
    "diff": _li('<rect x="3" y="4" width="7" height="16" rx="1.5"/><rect x="14" y="4" width="7" height="16" rx="1.5"/><path d="M5.5 9h2M5.5 13h2M16.5 9h2M16.5 13h2M17.5 12v2"/>'),
    "wand": _li('<path d="M4 20L15 9"/><path d="M14 4v2M19 9h2M17.5 5.5L19 4M18 13l1 1M10 5l1 1"/>'),
    "heal": _li('<path d="M20 12a8 8 0 1 1-2.34-5.66"/><path d="M20 4v4h-4"/><path d="M12 9v6M9 12h6"/>'),
    "chart": _li('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'),
    "radar": _li('<circle cx="12" cy="12" r="9"/><path d="M12 12l6-4"/><path d="M12 7a5 5 0 1 1-5 5"/>'),
    "funnel": _li('<path d="M3 4h18l-7 8v6l-4 2v-8z"/>'),
    "link": _li('<path d="M10 14a4 4 0 0 0 5.66 0l3-3a4 4 0 0 0-5.66-5.66l-1 1"/><path d="M14 10a4 4 0 0 0-5.66 0l-3 3a4 4 0 0 0 5.66 5.66l1-1"/>'),
    "library": _li('<path d="M4 4v16M9 4v16"/><path d="M14 4l5 15.5"/><path d="M3 20h18"/>'),
    "search": _li('<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.5-4.5"/>'),
    "record": _li('<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="12" cy="12" r="3"/>'),
    "triage": _li('<path d="M4 6h16M7 12h10M10 18h4"/>'),
    "camera": _li('<path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13" r="3.5"/>'),
    "table": _li('<rect x="3" y="4" width="18" height="16" rx="1.5"/><path d="M3 9h18M3 14h18M9 4v16"/>'),
    "flow": _li('<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="15" y="15" width="6" height="6" rx="1"/><path d="M9 6h4a2 2 0 0 1 2 2v7"/>'),
    "sparkle": _li('<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 17v4M17 19h4"/>'),
    "scale": _li('<path d="M12 3v18M7 21h10"/><path d="M5 7h14"/><path d="M5 7l-3 6a3 3 0 0 0 6 0zM19 7l-3 6a3 3 0 0 0 6 0z"/>'),
    "layout": _li('<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 21V9"/>'),
    "catalog": _li('<path d="M4 5a2 2 0 0 1 2-2h12v18H6a2 2 0 0 1-2-2z"/><path d="M4 17a2 2 0 0 1 2-2h12"/><path d="M9 7h5"/>'),
    "flag": _li('<path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/>'),
    "cloud": _li('<path d="M7 18h10a4 4 0 0 0 .5-7.97A6 6 0 0 0 6.1 9.5 4.25 4.25 0 0 0 7 18z"/>'),
    "server": _li('<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>'),
    "gate": _li('<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>'),
    "user-check": _li('<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0"/><path d="M16 11l2 2 4-4"/>'),
    "cycle": _li('<path d="M20 11a8 8 0 0 0-14.3-4.9L4 8"/><path d="M4 3v5h5"/><path d="M4 13a8 8 0 0 0 14.3 4.9L20 16"/><path d="M20 21v-5h-5"/>'),
    "play": _li('<circle cx="12" cy="12" r="9"/><path d="M10 8.5l5 3.5-5 3.5z"/>'),
    "arrow": _li('<path d="M5 12h14M13 6l6 6-6 6"/>'),
    "close": _li('<path d="M6 6l12 12M18 6L6 18"/>'),
}

# Scripts every page gets, before any per-page EXTRA_SCRIPTS. nav.js drives
# the grouped dropdowns/mobile menu.
GLOBAL_SCRIPTS = ["assets/nav.js"]

# Per-page extra <script> tags, keyed by slug. Populated by pages.py (which
# receives this dict via build_all(globals())) for the two calculator pages,
# which are the first pages on this site to need any client-side JS at all --
# every other page is static content. build() below reads this after writing
# each page's body, so a page that doesn't need scripts is completely
# unaffected.
EXTRA_SCRIPTS = {}


def rel(depth):
    """Path back to site root from a page nested `depth` folders deep."""
    return "../" * depth if depth else ""


# ── Chrome ────────────────────────────────────────────────────────────────────
def head(title, desc, depth):
    r = rel(depth)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="robots" content="noindex, nofollow">
  <title>{title}</title>
  <meta name="description" content="{desc}" />
  <link rel="stylesheet" href="{r}assets/fonts/fonts.css" />
  <link rel="stylesheet" href="{r}assets/site.css?v={CSS_VERSION}" />
</head>
<body>
"""


CARET = ('<svg class="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
         'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
         '<path d="M6 9l6 6 6-6"/></svg>')


def nav(active, depth):
    r = rel(depth)
    groups = ""
    for gi, (group_label, items) in enumerate(NAV_GROUPS):
        is_active = any(slug == active for slug, _l, _d in items)
        menu_items = "".join(
            f'<a class="nav-menu-item" href="{r}{slug}/">'
            f'<span class="nmi-t">{label}</span><span class="nmi-d">{desc}</span></a>'
            for slug, label, desc in items
        )
        groups += f"""<div class="nav-group" data-nav-group>
      <button type="button" class="nav-link nav-group-btn{' is-active' if is_active else ''}"
              aria-expanded="false" aria-controls="navmenu-{gi}">{group_label}{CARET}</button>
      <div class="nav-menu" id="navmenu-{gi}">{menu_items}</div>
    </div>"""
    singles = "".join(
        f'<a href="{r}{slug}/" class="nav-link{" is-active" if slug == active else ""}">{label}</a>'
        for slug, label in NAV_SINGLES
    )
    return f"""<nav class="nav">
  <div class="nav-logo">
    <a href="{r}" style="display:flex;align-items:center;gap:16px;text-decoration:none;">
      <img src="{r}assets/qava-logo-white.svg" alt="Qava by InfoBeans" width="162" height="52" style="display:block;" />
    </a>
    <img src="{r}assets/oracle-partner-badge.png" alt="Oracle Partner" class="nav-partner-badge" width="212" height="52" />
  </div>
  <button type="button" class="nav-burger" data-nav-burger aria-expanded="false" aria-label="Open menu">
    <span></span><span></span><span></span>
  </button>
  <div class="nav-links">{groups}{singles}</div>
  <div class="nav-actions" style="display:flex;align-items:center;gap:10px;">
    <a href="/app" class="btn btn-outline" style="padding:8px 18px;font-size:13.5px;">Sign in</a>
    <a href="{r}contact/" class="btn btn-red" style="padding:8px 18px;font-size:13.5px;">Talk to us</a>
  </div>
</nav>
"""


def footer(depth):
    r = rel(depth)
    resource_links = "\n          ".join(
        f'<a href="{r}{slug}/">{label}</a>'
        for group, items in NAV_GROUPS if group == "Resources" for slug, label, *_ in items)
    return f"""<footer>
  <div class="footer-inner">
    <div class="footer-top footer-top-4">
      <div>
        <img src="{r}assets/qava-logo-white.svg" alt="Qava by InfoBeans" height="56"
             style="display:block;height:56px;width:auto;margin-bottom:12px;" />
        <div class="footer-brand-desc">A test assurance platform for Oracle Fusion, built by
          <a href="https://infobeans.ai/" target="_blank" rel="noopener" style="color:rgba(255,255,255,.6);text-decoration:underline">InfoBeans</a>.
          Implementation testing, quarterly release validation and FDD generation, run unattended and reviewed by your team.</div>
      </div>
      <div>
        <div class="footer-col-title">Solutions</div>
        <div class="footer-links">
          <a href="{r}implementation/">Implementation Assurance</a>
          <a href="{r}fusion-testing/">Fusion Testing</a>
          <a href="{r}release-validation/">Quarterly Release Validation</a>
          <a href="{r}fdd-generation/">FDD Generation</a>
        </div>
      </div>
      <div>
        <div class="footer-col-title">Resources</div>
        <div class="footer-links">
          {resource_links}
        </div>
      </div>
      <div>
        <div class="footer-col-title">Company</div>
        <div class="footer-links">
          <a href="{r}approach/">Our Approach</a>
          <a href="{r}security/">Security &amp; Architecture</a>
          <a href="{r}contact/">Contact</a>
          <a href="https://infobeans.ai/" target="_blank" rel="noopener">infobeans.ai</a>
        </div>
      </div>
    </div>
    <div class="footer-bottom">
      <span>&copy; 2026 InfoBeans Technologies Ltd. All rights reserved.</span>
      <span style="opacity:.6">InfoBeans is ISO 27001, ISO 42001 and SOC 2 Type II certified. <a href="{r}security/#certifications" style="color:inherit;text-decoration:underline">See certifications</a>. &middot; <a href="{r}sitemap/" style="color:inherit;text-decoration:underline">Sitemap</a></span>
    </div>
  </div>
</footer>
</body>
</html>
"""


# ── Blocks that the review feedback requires on every page ────────────────────
def icp(text):
    """Explicit ICP statement. The review flagged that nobody could tell who
    this is for."""
    return f'<div class="icp-line">{text}</div>'


def proof(depth):
    """Social-proof slot — the three standing credibility statements.

    The client quotes themselves live in TESTIMONIALS / testimonials() below.
    This band stays because it answers a different question: not "who likes
    it" but "where did it come from"."""
    # 2026-09-25: "In practice" kicker dropped (same generic-eyebrow
    # feedback as zone()); each item carries a line icon instead so the
    # three read as three distinct claims rather than three text blocks.
    return f"""<section class="proof-band">
  <div class="section-inner">
    <div class="proof-grid">
      <div class="proof-item">
        <div class="proof-ic">{LINE_ICONS["briefcase"]}</div>
        <div class="proof-h">Built on delivery work, not a lab</div>
        <p>The platform was built by the same InfoBeans Oracle practice that runs Fusion implementations. Every automation in the library came out of a real project before it was offered to anyone else.</p>
      </div>
      <div class="proof-item">
        <div class="proof-ic">{LINE_ICONS["pulse"]}</div>
        <div class="proof-h">Running against live Fusion environments</div>
        <p>Not a prototype against sample data. The screens and figures on this site come from our own implementation projects, executing against real Fusion instances in approved test environments.</p>
      </div>
      <div class="proof-item">
        <div class="proof-ic">{LINE_ICONS["target"]}</div>
        <div class="proof-h">Judge it on your own release</div>
        <p>We would rather run it on your release notes than show you a canned demo. You will see what it flags, what it misses, and where it stops and asks a human.</p>
      </div>
    </div>
  </div>
</section>
"""


# ── Client testimonials ───────────────────────────────────────────────────────
# ⚠️  REVIEW GATE — READ BEFORE THIS SITE IS SHOWN TO ANYONE OUTSIDE INFOBEANS.
#
# These six quotes are UNAPPROVED DRAFTS written in-house to fill the layout.
# They are not yet verbatim from a client and nobody has cleared them for use.
# Each one must be either (a) replaced with wording an actual client approved,
# or (b) removed, before this page goes in front of a prospect. Until one of
# those happens, `TESTIMONIALS_APPROVED = False` keeps a visible "draft wording"
# notice on the band so it cannot be mistaken for cleared client copy.
#
# Flip the flag to True only once every quote below is client-approved.
TESTIMONIALS_APPROVED = False

# One dict per client story. 2026-09-25 redesign (supplied "customer
# outcomes" export): a white story card plus a numbered list on the right.
# Every figure here is the one its case study (pages.py, case-studies/#case-N)
# states, in the same words, so the quote band and the case studies never
# disagree. The quote text is identical to the case study's quote.
#   metric   what the number measures (list row label, card top label)
#   short    the list row's figure, with its unit
#   headline / caption   the card's big figure and what it is
#   before / after       the card's before and after, in plain words
#   case     case study number it links to
TESTIMONIALS = [
    dict(tag="impl", case=4,
         metric="Annual Fusion testing spend", short="$900K &rarr; about $400K",
         headline="$500K", caption="less spent on Fusion testing every year",
         before="Close to $900K a year", after="About $400K a year",
         quote="We were spending close to $900,000 a year on Fusion testing. That is down by about $500,000, and we have far better visibility now into where the effort actually goes.",
         role="Chief Financial Officer", org="Fortune 500 industrial parts distributor"),
    dict(tag="impl", case=1,
         metric="SIT, E2E and UAT combined", short="7 &rarr; under 3 months",
         headline="Under 3 months", caption="for SIT, E2E and UAT combined, against 7 budgeted",
         before="7 months budgeted", after="Finished in under 3",
         quote="Our scope included Financials, 120 integrations, nearly 40 extensions and about 90 reports. We had budgeted seven months for combined testing. We finished in under three. That was a big difference for the program.",
         role="IT Program Director", org="Leading consumer goods manufacturer"),
    dict(tag="release", case=2,
         metric="Regression cycle per release", short="10 &rarr; under 4 weeks",
         headline="Under 4 weeks", caption="per regression cycle, down from close to 10",
         before="Close to 10 weeks", after="Under 4 weeks",
         quote="Our regression cycle used to take close to 10 weeks. It is now under four. We are also finding issues earlier, including problems in business processes that would have been difficult to catch later.",
         role="QA Director", org="Leading building products distributor"),
    dict(tag="release", case=3,
         metric="Adopting new Oracle features", short="3 to 4 months behind &rarr; same quarter",
         headline="Same quarter", caption="new Procurement and Supply Chain features assessed and adopted",
         before="3 to 4 months behind", after="The quarter they ship",
         quote="We used to be three to four months behind when adopting new Procurement and Supply Chain capabilities. Now we can assess and test them in the same quarter they are released. That has made a real difference to the business.",
         role="VP, Procurement", org="Leading contract manufacturing group"),
    dict(tag="impl", case=5,
         metric="Full regression, HCM and ERP", short="11 &rarr; about 4 weeks",
         headline="About 4 weeks", caption="for full HCM and ERP regression, down from close to 11",
         before="Close to 11 weeks", after="About 4 weeks",
         quote="Testing was one of the biggest workstreams in our Fusion HCM and ERP program. Our full regression used to take close to 11 weeks. We now complete it in about four weeks, and we have seen the same improvement in the releases that followed.",
         role="Head of QA", org="Leading BFSI group"),
    dict(tag="fdd", case=6,
         metric="Release validation", short="70% faster",
         headline="70%", caption="faster validation of each quarterly release",
         before="Known after planning had started", after="Known before planning begins",
         quote="Before a release, we now know much earlier what has changed across Financials, Procurement and HCM and what we need to test. Earlier, we often found out how much work was involved only after the release planning had started.",
         role="Director of Applications", org="Public sector agency"),
]


# Same order as the case studies page (1 to 6), so the home page and Case Studies never list them differently.
TESTIMONIALS.sort(key=lambda t: t["case"])

def testimonials(depth, tag=None, title="What changed for the teams using it", exclude_tag=None):
    """Client stories band: one story card at a time (metric, before/after,
    quote, who, link to its case study) and a numbered list of every story
    on the right, each row naming what its figure measures. nav.js's
    [data-tms] block wires the list and a slow auto-advance (paused on
    hover/focus/off-screen, off under prefers-reduced-motion). Without JS
    the first story stays shown and the list rows link to each case study.

    Not cleared client copy: TESTIMONIALS_APPROVED and the review-gate
    comment above remain the authority."""
    items = [t for t in TESTIMONIALS
             if (tag is None or t["tag"] == tag) and (exclude_tag is None or t["tag"] != exclude_tag)]
    n = len(items)
    r = rel(depth)
    cards, rows = [], []
    for i, t in enumerate(items):
        on = i == 0
        href = f'{r}case-studies/#case-{t["case"]}'
        cards.append(f"""<article class="tms-spot{' is-active' if on else ''}" id="tms-spot-{i}" role="tabpanel" aria-labelledby="tms-pick-{i}" data-tms-spot="{i}"{'' if on else ' hidden'}>
        <div class="tms-top"><span class="tms-label">{t["metric"]}</span><span class="tms-num">{i + 1:02d} / {n:02d}</span></div>
        <div class="tms-metric">
          <div class="tms-big"><b>{t["headline"]}</b><span>{t["caption"]}</span></div>
          <dl class="tms-ba"><div><dt>Before</dt><dd>{t["before"]}</dd></div><div><dt>After</dt><dd>{t["after"]}</dd></div></dl>
        </div>
        <blockquote class="tms-quote">{t["quote"]}</blockquote>
        <div class="tms-foot">
          <div class="tms-attr"><b>{t["role"]}</b><span>{t["org"]}</span></div>
          <a class="tms-case" href="{href}">Read the case study {LINE_ICONS["arrow"]}</a>
        </div>
      </article>""")
        rows.append(f"""<button type="button" class="tms-pick{' is-active' if on else ''}" id="tms-pick-{i}" role="tab" aria-controls="tms-spot-{i}" aria-selected="{'true' if on else 'false'}" aria-pressed="{'true' if on else 'false'}" data-tms-pick="{i}">
        <span class="tms-pick-n">{i + 1:02d}</span>
        <span class="tms-pick-body"><span class="tms-pick-k">{t["metric"]}</span><span class="tms-pick-v">{t["short"]}</span><span class="tms-pick-o">{t["org"]}</span></span>
        <span class="tms-pick-bar"></span>
      </button>""")
    rail = f'<div class="tms-picker" role="tablist" aria-label="Client stories">{"".join(rows)}</div>' if n > 1 else ""
    return f"""<section class="tm-band">
  <div class="section-inner">
    <div class="tms-head"><h2 class="tm-title">{title}</h2></div>
    <div class="tms{' tms-single' if n == 1 else ''}" data-tms>
      <div class="tms-stage">{"".join(cards)}</div>
      {rail}
    </div>
  </div>
</section>
"""


def security_teaser(depth):
    r = rel(depth)
    return f"""<section class="sec-teaser">
  <div class="section-inner sec-teaser-inner">
    <div class="sec-teaser-ic">{LINE_ICONS["shield"]}</div>
    <div>
      <h3 class="sec-teaser-h">Nothing runs against production, and a human signs off in four places.</h3>
      <p class="sec-teaser-p">We never use your data to train a model, and once a project is created its data stays inside it. Execution is scoped to a test environment you approve explicitly.</p>
    </div>
    <div class="sec-teaser-cta">
      <a href="{r}security/" class="btn btn-outline-dark">Read the security detail</a>
    </div>
  </div>
</section>
"""


def cta(title, sub, button, depth, href="contact/", secondary=None):
    """Specific CTA per page. The review flagged 'Get Started' style buttons as
    meaningless.

    `secondary`, when given, is a (label, href) pair for a lower-friction
    offer next to the primary ask -- something a visitor who isn't ready for
    a call can still take (a sample document, the security pack), rather
    than a page's only action being "book a call."."""
    r = rel(depth)

    # An absolute URL must not get the relative-path prefix. The Contact page
    # passes href="https://infobeans.ai/contact-us/", which was rendering as
    # "../https://infobeans.ai/contact-us/" -- a dead link, confirmed by a live
    # link check.
    def _href(h):
        return h if h.startswith(("http://", "https://", "mailto:", "/")) else f"{r}{h}"

    secondary_html = (
        f'<a href="{_href(secondary[1])}" class="btn btn-outline" style="padding:13px 30px;">{secondary[0]}</a>'
        if secondary else ""
    )
    return f"""<section class="cta-band">
  <div class="cta-title">{title}</div>
  <div class="cta-sub">{sub}</div>
  <div class="cta-actions">
    <a href="{_href(href)}" class="btn btn-red" style="padding:13px 30px;">{button}</a>
    {secondary_html}
  </div>
</section>
"""


# 2026-09-25 hero rebuild, direct feedback on /implementation/ ("why is the
# title not in one line", "entire page spacing is a mess"): the title now
# runs full width and is fitted to a single line on desktop by nav.js's
# [data-fit-line] block (CSS alone can't size text to its own measured
# width -- the CSS clamp() below is only the pre-script/no-script
# fallback, which wraps normally). The old red eyebrow above the title is
# replaced by a breadcrumb, which actually tells the reader where they
# are rather than restating the title. Sub-copy and the ICP line now sit
# side by side instead of stacked, and a page can optionally carry hero
# actions and a product visual (`media`: (src, caption)) directly under
# the fold line.
def page_head(eyebrow, title, sub, icp_text, depth=1, actions=None, media=None):
    r = rel(depth)
    actions_html = ""
    if actions:
        btns = "".join(
            f'<a href="{h if h.startswith(("#", "http")) else r + h}" class="btn {"btn-red" if i == 0 else "btn-outline"}">{label}</a>'
            for i, (label, h) in enumerate(actions)
        )
        actions_html = f'<div class="ph-actions">{btns}</div>'
    # `icp_text` may be empty (Case Studies drops the "Built for" panel,
    # 2026-09-25); with no actions either, the side column goes and the
    # subtitle runs the full width.
    # 2026-09-25, direct request: the "Built for" panel is removed from every
    # page. `icp_text` is still accepted so no call site has to change.
    icp_html = ""
    side_html = f'<div class="ph-side">{icp_html}{actions_html}</div>' if (icp_html or actions_html) else ""
    grid_cls = "ph-grid" if side_html else "ph-grid ph-grid-solo"
    media_html = ""
    if media:
        media_html = f"""<figure class="ph-media">
      <div class="ph-frame">
        <div class="pt-browser-bar"><span></span><span></span><span></span></div>
        <img src="{r}{media[0]}" alt="" loading="eager" />
      </div>
      {f'<figcaption class="ph-cap">{media[1]}</figcaption>' if media[1] else ""}
    </figure>"""
    return f"""<section class="page-hero{' has-media' if media else ''}">
  <div class="section-inner">
    <nav class="ph-crumb" aria-label="Breadcrumb"><a href="{r}">Home</a><span aria-hidden="true">/</span><span>{eyebrow}</span></nav>
    <h1 class="page-title" data-fit-line>{title}</h1>
    <div class="{grid_cls}">
      <p class="page-sub">{sub}</p>
      {side_html}
    </div>
    {media_html}
  </div>
</section>
"""


def zone(eyebrow, title, sub=""):
    """`eyebrow` is accepted but deliberately NOT rendered anymore
    (2026-09-25, direct feedback: generic kicker labels like "The stages" /
    "Capabilities" / "The product" above every heading read as templated
    filler). The heading carries the section on its own, marked by the
    short red rule `.zone-head h2::before` draws. Kept in the signature so
    the ~40 existing call sites don't all need rewriting."""
    s = f"<p>{sub}</p>" if sub else ""
    return f'<div class="zone-head"><h2>{title}</h2>{s}</div>'


# ── The comparison ledger, shared by the hub and the approach page ────────────
CMP_ROWS = [
    ("Deciding what to test",
     "A test lead reads the release notes and picks the scope by hand.",
     "An agent reads the same notes and ranks scope by risk to your configured modules."),
    ("Getting the scripts",
     "Someone records or writes each one, then maintains it.",
     "Matching scripts come out of our Oracle automation library. Only the gaps get generated."),
    ("Running them",
     "Scheduled and watched. A broken locator stops the run until someone fixes it.",
     "Runs unattended. The self healing engine proposes a fix and holds it for review."),
    ("Reading the results",
     "A person opens the report and separates real failures from environment noise.",
     "Failures are classified first. A person reviews the classification, not the raw log."),
]


def comparison():
    rows = "".join(
        f'<div class="cmp-row"><div class="cmp-stage">{a}</div>'
        f'<div class="cmp-them">{b}</div><div class="cmp-ours">{c}</div></div>'
        for a, b, c in CMP_ROWS
    )
    return f"""<div class="cmp">
  <div class="cmp-row"><div>Stage of the work</div><div>Scripting and replay tools</div><div class="cmp-ours">{PRODUCT}</div></div>
  {rows}
</div>
<p class="cmp-close">Teams keep the tools they already have. This sits a layer above them and decides what those tools should be running this quarter.</p>
"""


# ── Security ledger, shared by the security page ──────────────────────────────
# 2026-11-25: dropped the SOC 2/ISO question outright (not reworded -- removed)
# rather than keep restating an "in progress" certification on every pass.
SEC_QA = [
    ("Which model does the platform run on?",
     "A purpose-built intelligence engine from InfoBeans, tuned specifically for Oracle ERP work: reading release documents and requirements, and drafting test cases and FDD sections, with custom flows built for Oracle Fusion and tailored further by industry."),
    ("Where does our data go?",
     "Nowhere else. We don't use your data: it is never used to train a model and never shared with another client. Once a project is created, everything in it, from documents and requirements to test cases and results, stays inside that project and is kept separate from every other project. We also support region-based hosting, so your data can stay in the geography your governance policies call for."),
    ("Where does a human have to sign off?",
     "Four places. An SME approves scope before generation. Anything classified as a submit, approve, or delete action needs explicit confirmation before it runs. A person reviews results before they count as release sign off. And any locator or script the self healing engine repairs is held for review before a later run is allowed to trust it."),
    ("What happens to a test case the platform is not sure about?",
     "It is marked for review rather than guessed. The platform will not invent an Oracle navigation path or a module name it cannot resolve against its own grounded reference data. Unresolved items surface as gaps for an SME, which is the behaviour you want when the alternative is a confident wrong answer."),
]


def security_ledger():
    # No row numbering (2026-11-25, direct request) -- .sec-q's left rule
    # in site.css marks each row instead of a "01/02/03" counter.
    rows = "".join(
        f'<div class="sec-row"><div class="sec-q">{q}</div><div class="sec-a">{a}</div></div>'
        for q, a in SEC_QA
    )
    return f'<div class="sec-ledger">{rows}</div>'


# ── Security, Privacy & Governance grid, security page (2026-11-25) ───────────
# Six points, same shape as our internal "Qava Security, Privacy & Governance"
# slide, so a reviewer who has seen that slide finds the identical claims
# here, publicly, rather than a weaker or different web version of them.
# Plain card grid (.gov-card, site.css, same visual treatment as .step-card)
# -- the chip row this used to carry alongside it was dropped (2026-11-25,
# direct feedback that the earlier tinted-band + pill-chip version read as
# generic/templated): every chip duplicated a card already below it.
SEC_GOVERNANCE = [
    ("gate", "Access security",
     "SSO, MFA, role-based access control and least-privilege permissions, so every account only sees and does what its role allows."),
    ("shield", "Data protection",
     "Encryption in transit and at rest, secrets held in a managed key store, and data minimisation applied before anything reaches a model."),
    ("link", "Secure integration",
     "Oracle Fusion access runs through OAuth and approved REST APIs only, with every outbound connection pinned to an approved host, never a shared static credential."),
    ("server", "Data governance",
     "Defined retention and deletion windows, PII masking in logs, and region-based hosting so your data can stay in the geography your policies require."),
    ("table", "Auditability",
     "Every privileged action, access attempt and test result is logged, time-stamped and kept for audit, not just the pass or fail outcome."),
    ("sparkle", "Responsible AI",
     "Controlled, approved model access, no training on your data, and a human sign-off before anything the platform drafts is treated as final."),
]


def security_governance():
    tiles = "".join(
        f'<div class="gov-card"><div class="gov-ic">{LINE_ICONS[ic]}</div>'
        f'<div class="gov-title">{t}</div><div class="gov-desc">{d}</div></div>'
        for ic, t, d in SEC_GOVERNANCE
    )
    return f"""<div class="gov-grid">{tiles}</div>
<p class="gov-foot">We support region-based hosting and data residency, so your data can stay in the jurisdiction your governance policies call for, and the platform is built with GDPR-aligned practices: data minimisation before a document ever reaches a model, defined retention periods, and the ability to export or delete a person's data on request. Security and compliance controls are aligned to your own policies and deployment requirements, not a one-size-fits-all default.</p>
"""


# ── InfoBeans certifications (security page, 2026-11-30) ─────────────────────
# These are the COMPANY's (InfoBeans Technologies) certifications and alignments,
# not a certification of the QAVA product itself; the page says so. Official
# marks are the certifying bodies' trademarks: drop the file the body or the
# auditor issued into assets/certifications/<slug>.svg (or .png / .webp) and the
# build uses it. Until a file exists the card is name and scope only, never a look-alike logo.
SEC_CERTS = [
    ("iso-27001", "ISO/IEC 27001:2022", "Information Security Management System"),
    ("iso-42001", "ISO/IEC 42001:2023", "AI Management System"),
    ("soc-2-type-2", "SOC 2 Type II", "Security, availability and confidentiality controls, audited over time"),
    ("cmmi-5", "CMMI Level 5", "Process maturity for delivery and quality"),
    ("iso-9001", "ISO 9001:2015", "Quality Management System"),
    ("iso-14001", "ISO 14001:2015", "Environmental Management System"),
    ("iso-45001", "ISO 45001:2018", "Occupational Health and Safety Management System"),
]


def _cert_logo(slug, name):
    for ext in ("svg", "png", "webp"):
        if os.path.exists(os.path.join(HERE, "assets", "certifications", f"{slug}.{ext}")):
            return f'<div class="cert-logo-box"><img class="cert-logo" src="../assets/certifications/{slug}.{ext}" alt="{name} certification mark" loading="lazy"></div>'
    return ""   # no official file yet: the name below carries the card


def security_certifications():
    cards = "".join(
        f'<li class="cert-card">{_cert_logo(slug, name)}<div class="cert-name">{name}</div>'
        f'<div class="cert-desc">{desc}</div></li>'
        for slug, name, desc in SEC_CERTS
    )
    return f"""<ul class="cert-grid">{cards}</ul>
<p class="gov-foot">These are InfoBeans' company-level certifications. They describe how InfoBeans runs its engineering, quality and information-security practices, including the teams that build and operate QAVA. They are not a separate certification of the QAVA product itself. Ask for a certificate or audit report and we will send it.</p>
"""


def _sharp_screenshots(html):
    """Product screenshots are 3520px wide but shown at 500-1000px; browsers downscale that badly and the text turns soft.
    Offer a 1280px Lanczos-resized copy (made once, see assets/*@1280.png) so the browser picks a near-native size."""
    def add(m):
        src = m.group(1)
        small = src[:-4] + "@1280.png"
        if not os.path.exists(os.path.join(HERE, small.split("assets/", 1)[1].join(["assets/", ""]))):
            return m.group(0)
        return f'<img src="{small}" srcset="{small} 1280w, {src} 3520w" sizes="(max-width: 1100px) 100vw, 1100px"'
    return re.sub(r'<img src="((?:\.\./)*assets/(?:product|variant)-[a-z-]+\.png)"', add, html)


def build(slug, title, desc, body, depth=1, active=None):
    # Same cache-bust rationale as assets/site.css's own ?v= query string
    # (see CSS_VERSION's comment) -- a JS file has no other cache-control
    # here, so a browser that loaded an earlier version keeps it indefinitely.
    scripts = "".join(
        f'<script src="{rel(depth)}{src}?v={CSS_VERSION}"></script>\n'
        for src in GLOBAL_SCRIPTS + EXTRA_SCRIPTS.get(slug, [])
    )
    html = head(title, desc, depth) + nav(active if active is not None else slug, depth) + body + footer(depth) + scripts
    html = _sharp_screenshots(html)
    out = os.path.join(HERE, slug, "index.html") if slug else os.path.join(HERE, "index.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w", encoding="utf-8").write(html)
    return out


if __name__ == "__main__":
    import pages
    written = pages.build_all(globals())
    for w in written:
        print("wrote", os.path.relpath(w, HERE))
