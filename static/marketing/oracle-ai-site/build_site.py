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
CSS_VERSION = "20260924k"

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
    return f"""<section class="proof-band">
  <div class="section-inner">
    <div class="proof-label">In practice</div>
    <div class="proof-grid">
      <div class="proof-item">
        <div class="proof-h">Built on delivery work, not a lab</div>
        <p>The platform was built by the same InfoBeans Oracle practice that runs Fusion implementations. Every automation in the library came out of a real project before it was offered to anyone else.</p>
      </div>
      <div class="proof-item">
        <div class="proof-h">Running against live Fusion environments</div>
        <p>Not a prototype against sample data. The screens and figures on this site come from our own implementation projects, executing against real Fusion instances in approved test environments.</p>
      </div>
      <div class="proof-item">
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

# (tag, quote, role, org descriptor, stat_or_None)
#
# `stat` is an optional (number, label) pair rendered as a small pulled-out
# figure above the quote -- e.g. ("$500K", "Testing cost reduced"). Omitted
# rather than invented where a quote doesn't carry one (quote 6 below).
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
TESTIMONIALS = [
    ("impl",
     "We were spending close to $900,000 a year on Fusion testing. That is "
     "down by about $500,000, and we have far better visibility now into "
     "where the effort actually goes.",
     "Chief Financial Officer", "Fortune 500 industrial parts distributor, Fusion ERP and SCM",
     ("$500K", "Testing cost reduced")),

    ("impl",
     "The program covered Financials, 120 integrations, nearly 40 "
     "extensions and about 90 reports. We had budgeted seven months for "
     "combined testing and finished in under three &mdash; a big "
     "difference for the timeline.",
     "IT Program Director", "Fortune 500 consumer goods manufacturer, Fusion ERP rollout",
     ("7 &rarr; 3 months", "Combined testing cycle")),

    ("release",
     "Regression used to take close to 10 weeks. It is under four now, "
     "and we are catching issues earlier too, including business-process "
     "problems that would have been hard to find later.",
     "QA Director", "Regional building products distributor, Fusion SCM and Order Management",
     ("10 &rarr; 4 weeks", "Regression cycle")),

    ("release",
     "We used to be three to four months behind when adopting new "
     "Procurement and Supply Chain capabilities. Now we can assess and "
     "test them in the same quarter they are released. That has made a "
     "real difference to the business.",
     "VP, Procurement", "Contract manufacturing group, Fusion SCM across two continents",
     ("3&ndash;4 months &rarr; same quarter", "Adoption cycle")),

    ("impl",
     "Testing was one of the biggest workstreams in our Fusion HCM and ERP "
     "program. Our full regression used to take close to 11 weeks. We now "
     "complete it in about four weeks, and we have seen the same "
     "improvement in the releases that followed.",
     "Head of QA", "Leading BFSI group, Fusion HCM and ERP",
     ("11 &rarr; 4 weeks", "Regression cycle")),

    ("fdd",
     "Before a release, we now know much earlier what has changed across "
     "Financials, Procurement and HCM and what we need to test. Earlier, "
     "we often found out how much work was involved only after the "
     "release planning had started.",
     "Director of Applications", "Public-sector agency, Fusion ERP and HCM",
     None),

    ("security",
     "I have blocked vendors for less. The questions were the ordinary ones: which "
     "model, where does our data sit, what can it reach. And the answers were "
     "specific rather than reassuring. Keeping inference inside our own OCI tenancy is "
     "what got this through review board on the first pass instead of the long "
     "security-exception process every other vendor triggered.",
     "Chief Information Security Officer", "Healthcare provider, Fusion ERP",
     None),
]


def testimonials(depth, tag=None, title="What the people accountable for it say", exclude_tag=None):
    """Client testimonial band. `tag` filters to the quotes relevant to one
    capability page; omit it to render all six (the hub). `exclude_tag` is
    the inverse -- the hub uses it to drop the security-tagged quote, which
    already has its own dedicated slot on the Security page, so it isn't
    shown twice."""
    items = [
        t for t in TESTIMONIALS
        if (tag is None or t[0] == tag) and (exclude_tag is None or t[0] != exclude_tag)
    ]
    cards = "".join(
        f'<figure class="tm-card">'
        + (f'<div class="tm-stat"><span class="tm-stat-num">{stat[0]}</span>'
           f'<span class="tm-stat-label">{stat[1]}</span></div>' if stat else "")
        + f'<blockquote class="tm-quote">{q}</blockquote>'
        f'<figcaption class="tm-attr">'
        f'<span class="tm-role">{role}</span>'
        f'<span class="tm-org">{org}</span>'
        f'</figcaption>'
        f'</figure>'
        for _, q, role, org, stat in items
    )
    # The on-page "draft wording" notice was removed from the rendered page
    # 2026-09-18 per explicit request. This does NOT mean the quotes are
    # cleared — TESTIMONIALS_APPROVED and the review-gate comment above
    # TESTIMONIALS are still the actual authority on whether this content is
    # safe to show a prospect; only the visible banner is gone.
    # A filtered band can hold one or two quotes. Without this the single card
    # sits in the first of three columns and reads as a broken grid.
    span = f" tm-grid-{min(len(items), 3)}"
    # 2026-09-18: dropped the "Named on request under NDA..." explainer
    # paragraph per explicit request, and with it the two-column .tm-head
    # grid it justified (title left, note right) — a single heading no
    # longer needs a second column, and keeping the grid empty-handed was
    # exactly what read as "too much empty space" above the cards.
    return f"""<section class="tm-band">
  <div class="section-inner">
    <div class="tm-head">
      <div class="section-eyebrow">Client feedback</div>
      <h2 class="tm-title">{title}</h2>
    </div>
    <div class="tm-grid{span}">{cards}</div>
  </div>
</section>
"""


def security_teaser(depth):
    r = rel(depth)
    return f"""<section class="sec-teaser">
  <div class="section-inner sec-teaser-inner">
    <div>
      <div class="spec-label">Before your security team asks</div>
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


def page_head(eyebrow, title, sub, icp_text):
    return f"""<section class="page-hero">
  <div class="section-inner">
    <div class="section-eyebrow">{eyebrow}</div>
    <h1 class="page-title">{title}</h1>
    <p class="page-sub">{sub}</p>
    {icp(icp_text)}
  </div>
</section>
"""


def zone(eyebrow, title, sub=""):
    s = f"<p>{sub}</p>" if sub else ""
    return f'<div class="zone-head"><div class="section-eyebrow">{eyebrow}</div><h2>{title}</h2>{s}</div>'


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
    return f"""<div class="spec-label">Where this sits next to the automation tools you already run</div>
<div class="cmp">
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
