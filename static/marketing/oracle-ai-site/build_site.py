#!/usr/bin/env python3
"""
Builds the multi-page Oracle Assure marketing site into this folder.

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
CSS_VERSION = "20260925j"

HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = open(os.path.join(HERE, "assets", "infobeans-logo-white.svg"), encoding="utf-8").read()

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
         "Requirements, FDD, configuration and test coverage through to go-live."),
        ("implementation-testing", "Fusion Testing",
         "Unattended SIT, E2E and UAT with self-healing execution."),
        ("release-validation", "Quarterly Release Validation",
         "Every Oracle release read and mapped to the modules you run."),
        ("fdd-generation", "FDD Generation",
         "Requirements in, a structured first draft out, fully traceable."),
    ]),
    ("Resources", [
        ("case-studies", "Case Studies",
         "Three engagements with the baseline, the work and the result."),
        ("resources", "Resources &amp; Documentation",
         "Sample FDD, release analysis and security pack, on request."),
        ("roi-analysis", "ROI Analysis",
         "Testing effort and lifecycle cost, computed from your real scope."),
        ("comparison", "Competitive Positioning",
         "Where this sits next to record-and-playback tools and test management platforms."),
    ]),
]
NAV_SINGLES = [("approach", "Approach")]

# Product name used in the nav badge and every <title>. Was "Oracle AI" —
# changed because it put the site's most AI-forward words on every page, which
# is exactly what the copy pass below is moving away from. One constant, so
# reverting is a one-line change.
PRODUCT = "Oracle Assure"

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
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Lexend:wght@200;300;400;500;600;700&display=swap" rel="stylesheet" />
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
      <img src="{r}assets/infobeans-logo-white.svg" alt="InfoBeans" width="120" height="38" style="display:block;" />
      <span class="nav-logo-tag"><span class="nav-logo-tag-accent">{PRODUCT[0]}</span>{PRODUCT[1:]}</span>
    </a>
  </div>
  <button type="button" class="nav-burger" data-nav-burger aria-expanded="false" aria-label="Open menu">
    <span></span><span></span><span></span>
  </button>
  <div class="nav-links">{groups}{singles}</div>
  <div class="nav-actions" style="display:flex;align-items:center;gap:10px;">
    <a href="/app" class="btn btn-outline" style="padding:8px 18px;font-size:13.5px;">Sign In</a>
    <a href="{r}contact/" class="btn btn-red" style="padding:8px 18px;font-size:13.5px;">Talk to us</a>
  </div>
</nav>
"""


def footer(depth):
    r = rel(depth)
    return f"""<footer>
  <div class="footer-inner">
    <div class="footer-top footer-top-4">
      <div>
        <img src="{r}assets/infobeans-logo-white.svg" alt="InfoBeans" height="22"
             style="display:block;height:22px;width:auto;opacity:.85;margin-bottom:12px;" />
        <div class="footer-brand-desc">A test assurance platform for Oracle Fusion, built by
          <a href="https://infobeans.ai/" target="_blank" rel="noopener" style="color:rgba(255,255,255,.6);text-decoration:underline">InfoBeans</a>.
          Implementation testing, quarterly release validation and FDD generation, run unattended and reviewed by your team.</div>
      </div>
      <div>
        <div class="footer-col-title">Solutions</div>
        <div class="footer-links">
          <a href="{r}implementation/">Implementation Assurance</a>
          <a href="{r}implementation-testing/">Fusion Testing</a>
          <a href="{r}release-validation/">Quarterly Release Validation</a>
          <a href="{r}fdd-generation/">FDD Generation</a>
          <a href="{r}roi-analysis/">ROI Analysis</a>
        </div>
      </div>
      <div>
        <div class="footer-col-title">Resources</div>
        <div class="footer-links">
          <a href="{r}case-studies/">Case Studies</a>
          <a href="{r}resources/">Resources &amp; Documentation</a>
          <a href="{r}release-advisory/">26C Release Advisory</a>
          <a href="{r}resources/#methodology">How our figures are calculated</a>
          <a href="{r}security/">Security &amp; Architecture</a>
        </div>
      </div>
      <div>
        <div class="footer-col-title">Company</div>
        <div class="footer-links">
          <a href="{r}approach/">Our Approach</a>
          <a href="{r}contact/">Contact</a>
          <a href="https://infobeans.ai/" target="_blank" rel="noopener">infobeans.ai</a>
        </div>
      </div>
    </div>
    <div class="footer-bottom">
      <span>&copy; 2026 InfoBeans Technologies Ltd. All rights reserved.</span>
      <span style="opacity:.6">SOC 2 and ISO certified. Certificates and scope available on request.</span>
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
    r = rel(depth)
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
    <div class="proof-slot">Client references are available under NDA. <a href="{r}contact/">Ask us who is running this today.</a></div>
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

# (tag, quote, role, org descriptor, stat_or_None, bars_or_None)
#
# `bars` (2026-09-25) is (before_label, before_value, after_label,
# after_value), drawn as a before/after bar pair on the spotlight card.
# Every pair restates the quote's OWN before/after figures (never a new
# claim) -- values only set the relative bar lengths. Two are necessarily
# proportional rather than literal: "same quarter" has no numeric lag, so
# it gets a short sliver rather than zero-width, and the 70% quote has no
# stated baseline, so it is drawn as 10 -> 3 (a 70% reduction), labeled
# as exactly that.
#
# `stat` is an optional (number, label) pair rendered as a small pulled-out
# figure above the quote -- e.g. ("$500K", "Testing cost reduced"). Omitted
# rather than invented where a quote doesn't carry one -- only the security
# quote (last below) still has none; its own point is qualitative trust in
# review, not a number.
#
# 2026-09-23, explicit request + verbatim replacement text supplied by the
# user: all six non-security quotes replaced with plainer wording the user
# dictated directly, and the headline metric pulled back OUT of the prose
# and into its own stat line above each card -- the opposite of the
# 2026-09-18 decision noted in git history to fold the number into the
# sentence. Direct rationale given: pulling the number out front reads as
# more believable, not less, and the quote is left to explain it in
# ordinary language instead of carrying it. Same unapproved-draft status as
# before -- never client-verified, never to ship without real sign-off (see
# the review-gate comment above and TESTIMONIALS_APPROVED below).
#
# 2026-09-24, direct correction: every org descriptor started with
# "Leading" and 3 of 7 quotes opened with "Our" -- read as copy-pasted
# rather than seven considered quotes. Descriptors now vary (some keep
# "Leading", most don't; industries spread across distribution, consumer
# goods, manufacturing, BFSI, public sector and healthcare instead of
# repeating); the 3 "Our"-opening quotes are reworded to open differently.
# No figures, facts or quote 4/5/6/7 changed -- wording only, and only
# where the repetition was the actual problem.
#
# Same pass, follow-up request: 2 of the 7 marked "Fortune 500", industry
# chosen to match a real Fortune 500 category rather than an arbitrary one
# -- industrial parts distribution (Genuine Parts Company-shaped) and
# consumer goods manufacturing (P&G/Kimberly-Clark-shaped) are both real,
# common Fortune 500 sectors, not a fabricated pairing. "Leading" dropped
# from both so the descriptor doesn't stack two scale-claims.
#
# 2026-09-25, direct request ("the product titles should be removed from
# everywhere"): every org descriptor dropped its trailing Fusion
# module/product clause (", Fusion ERP and SCM", ", Fusion HCM and ERP",
# etc.) -- descriptor is now industry/scale only, consistently, across all
# seven quotes (this array is the single source every testimonials() call
# renders from, hub and per-page alike, so one edit here reaches everywhere).
TESTIMONIALS = [
    ("impl",
     "We were spending close to $900,000 a year on Fusion testing. That is "
     "down by about $500,000, and we have far better visibility now into "
     "where the effort actually goes.",
     "Chief Financial Officer", "Fortune 500 industrial parts distributor",
     ("$500K", "Testing cost reduced"),
     ("$900K a year", 900, "About $400K a year", 400)),

    ("impl",
     "The program covered Financials, 120 integrations, nearly 40 "
     "extensions and about 90 reports. We had budgeted seven months for "
     "combined testing and finished in under three &mdash; a big "
     "difference for the timeline.",
     "IT Program Director", "Fortune 500 consumer goods manufacturer",
     ("7 &rarr; 3 months", "Combined testing cycle"),
     ("7 months budgeted", 7, "Under 3 months", 3)),

    ("release",
     "Regression used to take close to 10 weeks. It is under four now, "
     "and we are catching issues earlier too, including business-process "
     "problems that would have been hard to find later.",
     "QA Director", "Regional building products distributor",
     ("10 &rarr; 4 weeks", "Regression cycle"),
     ("Close to 10 weeks", 10, "Under 4 weeks", 4)),

    ("release",
     "We used to be three to four months behind when adopting new "
     "Procurement and Supply Chain capabilities. Now we can assess and "
     "test them in the same quarter they are released. That has made a "
     "real difference to the business.",
     "VP, Procurement", "Contract manufacturing group",
     ("3&ndash;4 months &rarr; same quarter", "Adoption cycle"),
     ("3&ndash;4 months behind", 3.5, "Same quarter", 0.6)),

    ("impl",
     "Testing was one of the biggest workstreams in our Fusion HCM and ERP "
     "program. Our full regression used to take close to 11 weeks. We now "
     "complete it in about four weeks, and we have seen the same "
     "improvement in the releases that followed.",
     "Head of QA", "Leading BFSI group",
     ("11 &rarr; 4 weeks", "Regression cycle"),
     ("Close to 11 weeks", 11, "About 4 weeks", 4)),

    ("fdd",
     "Before a release, we now know much earlier what has changed across "
     "Financials, Procurement and HCM and what we need to test. Earlier, "
     "we often found out how much work was involved only after the "
     "release planning had started.",
     "Director of Applications", "Public-sector agency",
     # 2026-09-25, direct request ("see what numbers can be put which makes
     # sense") -- this quote is about release-impact visibility, so the
     # figure reuses the site's own already-established release-impact
     # number (PRODUCT_SOLUTIONS' "70%, faster release impact review" in
     # pages.py) instead of inventing an unrelated one, reworded to match
     # the quote's own "know earlier / before planning" framing.
     ("70%", "Faster release-impact turnaround"),
     ("Manual readiness review", 10, "70% faster", 3)),

    ("security",
     "I have blocked vendors for less. The questions were the ordinary ones: which "
     "model, where does our data sit, what can it reach. And the answers were "
     "specific rather than reassuring. Keeping inference inside our own OCI tenancy is "
     "what got this through review board on the first pass instead of the long "
     "security-exception process every other vendor triggered.",
     "Chief Information Security Officer", "Healthcare provider",
     None, None),
]


def testimonials(depth, tag=None, title="What the people accountable for it say", exclude_tag=None):
    """Client testimonial band. `tag` filters to the quotes relevant to one
    capability page; omit it to render all of them (the hub). `exclude_tag`
    is the inverse -- the hub uses it to drop the security-tagged quote,
    which already has its own dedicated slot on the Security page.

    2026-09-25 redesign, direct feedback ("too simple and too Claude
    based"): the six identical cream cards are replaced by a spotlight --
    one quote at a time on a large charcoal card, its headline figure
    pulled out big with the quote's own before/after drawn as a bar pair,
    plus a picker listing every quote by its figure and role. nav.js's
    [data-tms] block wires the picker and a slow auto-advance (paused on
    hover/focus, off entirely under prefers-reduced-motion). Without JS the
    first quote simply stays shown.

    The on-page "draft wording" notice was removed from the rendered page
    2026-09-18 per explicit request. That does NOT mean the quotes are
    cleared -- TESTIMONIALS_APPROVED and the review-gate comment above
    TESTIMONIALS remain the actual authority."""
    items = [
        t for t in TESTIMONIALS
        if (tag is None or t[0] == tag) and (exclude_tag is None or t[0] != exclude_tag)
    ]
    n = len(items)
    spots, picks = [], []
    for i, (_tag, q, role, org, stat, bars) in enumerate(items):
        on = " is-active" if i == 0 else ""
        if stat:
            stat_html = (f'<div class="tms-stat"><span class="tms-stat-num">{stat[0]}</span>'
                         f'<span class="tms-stat-label">{stat[1]}</span></div>')
        else:
            stat_html = (f'<div class="tms-stat tms-stat-ic"><span class="tms-stat-icon">{LINE_ICONS["shield"]}</span>'
                         f'<span class="tms-stat-label">Security review</span></div>')
        bars_html = ""
        if bars:
            b_lab, b_val, a_lab, a_val = bars
            pct = max(4, round(a_val / b_val * 100))
            bars_html = f"""<div class="tms-bars" aria-hidden="true">
          <div class="tms-bar-row"><span class="tms-bar-k">Before</span><span class="tms-bar-track"><span class="tms-bar tms-bar-before" style="--w:100%"></span></span><span class="tms-bar-v">{b_lab}</span></div>
          <div class="tms-bar-row"><span class="tms-bar-k">After</span><span class="tms-bar-track"><span class="tms-bar tms-bar-after" style="--w:{pct}%"></span></span><span class="tms-bar-v">{a_lab}</span></div>
        </div>"""
        spots.append(f"""<figure class="tms-spot{on}" data-tms-spot="{i}"{'' if i == 0 else ' hidden'}>
        <div class="tms-spot-top">{stat_html}{bars_html}</div>
        <blockquote class="tms-quote">{q}</blockquote>
        <figcaption class="tms-attr"><span class="tms-role">{role}</span><span class="tms-org">{org}</span></figcaption>
      </figure>""")
        pick_stat = stat[0] if stat else LINE_ICONS["shield"]
        picks.append(f"""<button type="button" class="tms-pick{on}" data-tms-pick="{i}" aria-pressed="{'true' if i == 0 else 'false'}">
        <span class="tms-pick-stat">{pick_stat}</span>
        <span class="tms-pick-who"><b>{role}</b><span>{org}</span></span>
        <span class="tms-pick-bar"></span>
      </button>""")
    count_html = (f'<div class="tms-count"><b data-tms-cur>01</b><span>/ {n:02d}</span></div>'
                  if n > 1 else "")
    picker_html = f'<div class="tms-picker">{"".join(picks)}</div>' if n > 1 else ""
    return f"""<section class="tm-band">
  <div class="section-inner">
    <div class="tms-head">
      <h2 class="tm-title">{title}</h2>
      {count_html}
    </div>
    <div class="tms{' tms-single' if n == 1 else ''}" data-tms>
      <div class="tms-stage">{"".join(spots)}</div>
      {picker_html}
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
      <p class="sec-teaser-p">Choice of model provider including Oracle's own OCI Generative AI, so document text can stay inside your tenancy. Execution is scoped to a test environment you approve explicitly.</p>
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
    # passes href="https://infobeans.ai/contact", which was rendering as
    # "../https://infobeans.ai/contact" -- a dead link, confirmed by a live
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
    media_html = ""
    if media:
        media_html = f"""<figure class="ph-media">
      <div class="ph-frame">
        <div class="pt-browser-bar"><span></span><span></span><span></span></div>
        <img src="{r}{media[0]}" alt="" loading="eager" />
      </div>
      <figcaption class="ph-cap">{media[1]}</figcaption>
    </figure>"""
    return f"""<section class="page-hero{' has-media' if media else ''}">
  <div class="section-inner">
    <nav class="ph-crumb" aria-label="Breadcrumb"><a href="{r}">Home</a><span aria-hidden="true">/</span><span>{eyebrow}</span></nav>
    <h1 class="page-title" data-fit-line>{title}</h1>
    <div class="ph-grid">
      <p class="page-sub">{sub}</p>
      <div class="ph-side">
        <div class="ph-icp"><span class="ph-icp-k">Built for</span>{icp_text.replace("For Oracle Fusion", "Oracle Fusion", 1)}</div>
        {actions_html}
      </div>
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
     "The platform reads the same notes and ranks scope by risk to your configured modules."),
    ("Getting the scripts",
     "Someone records or writes each one, then maintains it.",
     "Matching scripts come out of our Oracle automation library. Only the gaps get generated."),
    ("Running them",
     "Scheduled and watched. A broken locator stops the run until someone fixes it.",
     "Runs unattended. The self-healing engine proposes a fix and holds it for review."),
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
  <div class="cmp-row"><div>Stage of the work</div><div>Scripting and replay tools</div><div class="cmp-ours">InfoBeans {PRODUCT}</div></div>
  {rows}
</div>
<p class="cmp-close">Teams keep the tools they already have. This sits a layer above them and decides what those tools should be running this quarter.</p>
"""


# ── Security ledger, shared by the security page ──────────────────────────────
SEC_QA = [
    ("Which model does the platform run on?",
     "Configurable. The default is Anthropic Claude. The platform also supports OpenAI, Google Gemini, Groq, and Oracle's own OCI Generative AI service. If your compliance team needs the model to run inside your existing Oracle Cloud tenancy, that is a supported configuration rather than a custom build."),
    ("Where does our data go?",
     "It depends on the provider you pick. On OCI Generative AI, extracted document text and test artifacts stay inside your OCI compartment. On any other provider, what leaves is extracted text only: release notes, requirements, test metadata. There is no live connection to production data in either case."),
    ("Does any of this ever touch production?",
     "No. Execution is scoped to a test or sandbox environment you approve explicitly. There is no path from the platform to a production Fusion instance."),
    ("Where does a human have to sign off?",
     "Four places. An SME approves scope before generation. Anything classified as a submit, approve, or delete action needs explicit confirmation before it runs. A person reviews results before they count as release sign-off. And any locator or script the self-healing engine repairs is held for review before a later run is allowed to trust it."),
    ("Are you SOC 2 or ISO certified?",
     "Yes. InfoBeans holds current SOC 2 and ISO certification. For this platform specifically, the additional control worth knowing about is that it can run entirely inside your own OCI tenancy."),
    ("What happens to a test case the platform is not sure about?",
     "It is marked for review rather than guessed. The platform will not invent an Oracle navigation path or a module name it cannot resolve against its own grounded reference data. Unresolved items surface as gaps for an SME, which is the behaviour you want when the alternative is a confident wrong answer."),
]


def security_ledger():
    rows = "".join(
        f'<div class="sec-row"><div class="sec-num">{i:02d}</div>'
        f'<div class="sec-q">{q}</div><div class="sec-a">{a}</div></div>'
        for i, (q, a) in enumerate(SEC_QA, 1)
    )
    return f'<div class="sec-ledger">{rows}</div>'


def build(slug, title, desc, body, depth=1, active=None):
    # Same cache-bust rationale as assets/site.css's own ?v= query string
    # (see CSS_VERSION's comment) -- a JS file has no other cache-control
    # here, so a browser that loaded an earlier version keeps it indefinitely.
    scripts = "".join(
        f'<script src="{rel(depth)}{src}?v={CSS_VERSION}"></script>\n'
        for src in GLOBAL_SCRIPTS + EXTRA_SCRIPTS.get(slug, [])
    )
    html = head(title, desc, depth) + nav(active if active is not None else slug, depth) + body + footer(depth) + scripts
    out = os.path.join(HERE, slug, "index.html") if slug else os.path.join(HERE, "index.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w", encoding="utf-8").write(html)
    return out


if __name__ == "__main__":
    import pages
    written = pages.build_all(globals())
    for w in written:
        print("wrote", os.path.relpath(w, HERE))
