#!/usr/bin/env python3
"""
SIDE PAGE, not part of the live site build.

Generates static/marketing/oracle-ai-site/variant-c/index.html — a full
redesign of the hub page around "Option C" (Oracle Fusion end-to-end,
sequenced as requirements -> go-live -> every release after, instead of
leading with testing). Never run by build_site.py's own __main__ block and
never linked from nav/footer/sitemap. Deliberately separate from
build_site.py/pages.py so the real site build is untouched — run this
script by hand only, view the result at
/marketing/oracle-ai-site/variant-c/, delete both once a decision is made.

Also generates three matching sub-pages under this same folder --
variant-c/implementation-testing/, variant-c/release-validation/,
variant-c/fdd-generation/ -- so the hub's capability cards link to a
complete, self-contained variant experience instead of jumping back out to
the real top-level pages. Their body content is copied from pages.py's real
sub-pages almost verbatim (that copy was never in question) with two
changes: the per-page "Client feedback" testimonial band is dropped (same
call already made on this variant's hub, since the hub already carries
testimonials -- see the "remove Client feedback from implementation
testing / same for release and fdd" instructions), and internal nav/footer
links are repointed to stay inside variant-c/ instead of escaping to the
real site.

Reuses build_site.py's real chrome/helpers (head/nav/footer/zone/page_head/
security_teaser/cta) UNMODIFIED so this renders with the site's actual CSS
and components rather than a hand-rolled mockup -- but every piece of this
draft's own content (proof band without the NDA line, the lifecycle-stage
comparison table, the testimonials, the spacing overrides) is fully local to
this file. 2026-09-18: earlier drafts of this script leaned on temporary
edits to build_site.py/pages.py/site.css themselves, which put draft-only
changes on the same files the real site builds from -- confusing, and the
opposite of the point of a side page. Nothing in build_site.py or pages.py
should ever need to change for this file to work.
"""
import os
import build_site as g
import pages as _pages  # for ICP only -- does not call _pages.build_all()

OUT_ROOT = os.path.join(g.HERE, "variant-c")

# The 3 capability slugs that get a real variant sub-page. Kept as one list
# so the hub's card hrefs, the nav/footer link-repointing, and the actual
# page-building loop below can never drift out of sync with each other.
VARIANT_SLUGS = {"fdd-generation", "implementation-testing", "release-validation"}

# Cache-bust only this page's own CSS reference -- avoids the "edited CSS,
# browser still shows the old one" trap from earlier in this session, without
# touching build_site.py's head() or its (unversioned) real-site behavior.
VARIANT_CSS_VERSION = "20260918-c1"


def variant_rel(depth):
    """Path from a variant-c page back to the variant-c folder itself
    (never to the real site root) -- "" at the hub, "../" one level down."""
    return "../" * (depth - 1) if depth > 1 else ""


def repoint_links(html, depth):
    """Take real nav()/footer() html and redirect the 3 capability slugs to
    their variant-c sibling instead of the real top-level page. Every other
    link (Approach, Security, Resources, Contact, site root) is left
    pointing at the real site on purpose -- only these 3 pages have a
    variant counterpart to send visitors to."""
    real_prefix = g.rel(depth)
    vr = variant_rel(depth)
    for slug in VARIANT_SLUGS:
        html = html.replace(f'href="{real_prefix}{slug}/"', f'href="{vr}{slug}/"')
    return html


def write_page(slug, depth, title, desc, body_html, active):
    # build_site.py's own head() now carries its own cache-bust query
    # string (?v=CSS_VERSION) -- swap it for this file's own version instead
    # of assuming the un-versioned bare href this replace originally
    # targeted. Functionally the same file either way; keeping the two
    # versions distinguishable is just clearer when debugging which build
    # produced a given page.
    head_html = g.head(title, desc, depth).replace(
        f'href="{g.rel(depth)}assets/site.css?v={g.CSS_VERSION}"',
        f'href="{g.rel(depth)}assets/site.css?v={VARIANT_CSS_VERSION}"',
    )
    nav_html = repoint_links(g.nav(active, depth), depth)
    footer_html = repoint_links(g.footer(depth), depth)
    html = head_html + variant_style_overrides + nav_html + body_html + footer_html
    out = os.path.join(OUT_ROOT, slug, "index.html") if slug else os.path.join(OUT_ROOT, "index.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w", encoding="utf-8").write(html)
    return out


DEPTH = 1
R = g.rel(DEPTH)  # "../" -- this page lives one folder deep

caps = [
    ("fdd-generation", "FDD Generation",
     "Send us the requirements and get back a structured FDD on your own templates. "
     "Your SME reviews it line by line instead of drafting from a blank page, and "
     "every section traces back to the requirement it came from.",
     "85%", "faster first FDD draft"),
    ("implementation-testing", "Implementation Testing",
     "We plan coverage against every Oracle pillar, then pull proven scripts from our "
     "library instead of writing from scratch. The suite runs overnight, and a broken "
     "locator gets fixed and held for review before the next run trusts it.",
     "90%", "less time writing test scripts by hand"),
    ("release-validation", "Quarterly Release Validation",
     "Every release gets read and mapped to the modules you actually run, not tested "
     "in the abstract. Your existing regression gets reused, not rewritten, and "
     "nothing reaches your users until it's signed off.",
     "70%", "faster release impact review"),
]
cards = "".join(
    f'<a href="{s}/" class="hero-preview-card">'
    f'<div class="hero-preview-title">{t}</div>'
    f'<div class="hero-preview-desc">{d}</div>'
    f'<div class="hero-preview-num">{n}</div>'
    f'<div class="hero-preview-num-label">{lbl}</div>'
    f'<div class="hero-preview-link">See how it works &rarr;</div></a>'
    for s, t, d, n, lbl in caps
)

# Local to this side page only — deliberately NOT added to build_site.py's
# shared TESTIMONIALS list, which also feeds the live index.html. Same
# review-gate status as that list: unapproved draft wording written
# in-house to show the requested angles, never client-verified, never to
# ship without real sign-off. Six angles requested: annual cost saved,
# implementation testing + integrations/extensions + reports finishing
# faster than planned, cycle-time saved plus a caught Fusion-specific
# production risk, competitive edge, hours/days saved on a bigger scale
# than the existing "6 weeks" quote, and the release-advisor angle
# (what's new / what to adopt / effort required).
VARIANT_TESTIMONIALS = [
    ("Our overall Fusion testing budget, tooling included, was close to "
     "$900,000 a year. We've cut close to $500,000 of that out. It's two of "
     "our own people running it part of their week now.",
     "Chief Financial Officer", "Industrial parts distributor, Fusion ERP and SCM"),

    ("Our scope was financials, 45 integrations, close to 40 extensions, and "
     "the full report set. We'd budgeted 10 weeks for testing. It came in at "
     "under 5. Nobody on the steering committee believed the schedule when "
     "we first proposed it.",
     "IT Program Director", "Consumer goods manufacturer, Fusion ERP rollout"),

    ("Our regression cycle used to run close to 10 weeks. It's under 4 now. "
     "The bigger thing was catching a bug where an order could get marked "
     "as shipped without the bill of lading ever being generated. That "
     "would have caused real problems downstream if it had gone through.",
     "QA Director", "Building products distributor, Fusion SCM and Order Management"),

    ("We run the same Oracle stack as our biggest competitor. We used to be three "
     "or four months behind on adopting anything new in a release. We're not "
     "anymore. Sales has started using that in pitches, which is not something I "
     "expected out of a testing tool.",
     "VP, Supply Chain", "Contract manufacturer, Fusion SCM across two continents"),

    ("This was a multi-year Fusion HCM and ERP implementation, and testing "
     "was one of the largest line items across the whole program. Full "
     "regression used to take close to 14 weeks. It's about 9 working days "
     "now, and that held up on the second release too, not just the first.",
     "Head of QA", "Regional insurance carrier, Fusion HCM and ERP"),

    ("Before a release lands we get told what actually changed, what's worth "
     "adopting this quarter, and roughly what it will take to do it. That last "
     "part used to be a surprise, usually after we'd already committed to a date.",
     "Director of Applications", "State government agency, Fusion ERP and HCM"),
]
_tm_cards = "".join(
    f'<figure class="tm-card">'
    f'<blockquote class="tm-quote">{q}</blockquote>'
    f'<figcaption class="tm-attr">'
    f'<span class="tm-role">{role}</span>'
    f'<span class="tm-org">{org}</span>'
    f'</figcaption>'
    f'</figure>'
    for q, role, org in VARIANT_TESTIMONIALS
)
variant_testimonials_html = f"""<section class="tm-band">
  <div class="section-inner">
    <div class="tm-head">
      <div class="section-eyebrow">Client feedback</div>
      <h2 class="tm-title">What the people accountable for it say</h2>
    </div>
    <div class="tm-grid tm-grid-3">{_tm_cards}</div>
  </div>
</section>
"""

# Local to this side page only — the shared build_site.py::comparison()/
# CMP_ROWS also render on the Approach page, unchanged; this answers the
# reviewer's own question ("why focus this analysis on testing only, why
# not implementation / hypercare / quarterly release as the stages") with a
# concrete alternative scoped to this draft, not a change to the shared
# table other pages still use.
LIFECYCLE_ROWS = [
    ("Implementation",
     "Testing gets scoped by hand once requirements are signed off.",
     "Coverage is planned against every Oracle pillar from the same requirements the FDDs came from."),
    ("Go-live &amp; hypercare",
     "Everyone watches dashboards for the first few weeks and hopes nothing breaks.",
     "Automated checks keep running against the live system through hypercare, not just at go-live."),
    ("Quarterly release",
     "Someone reads Oracle's readiness doc and decides what to test by hand.",
     "The release gets read and mapped to the modules you run before anyone opens a ticket."),
    ("Ongoing documentation",
     "Requirements and FDDs drift out of sync as scope changes.",
     "Every generated FDD and executed test case ties back to the requirement it came from."),
]
_lifecycle_rows_html = "".join(
    f'<div class="cmp-row"><div class="cmp-stage">{a}</div>'
    f'<div class="cmp-them">{b}</div><div class="cmp-ours">{c}</div></div>'
    for a, b, c in LIFECYCLE_ROWS
)
lifecycle_comparison_html = f"""<div class="spec-label">Across your Oracle Fusion program</div>
<div class="cmp">
  <div class="cmp-row"><div>Stage of the work</div><div>Most teams</div><div class="cmp-ours">InfoBeans {g.PRODUCT}</div></div>
  {_lifecycle_rows_html}
</div>
<p class="cmp-close">This sits across the whole program, not just this quarter's tests.</p>
"""

# Local copy of build_site.py::proof(), kept separate for this variant's own
# proof-label/layout differences. The shared proof() function has since also
# had the "Client references are available under NDA..." line dropped.
proof_html = f"""<section class="proof-band">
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
  </div>
</section>
"""

# Scoped, page-local style overrides -- never touches assets/site.css.
# Injected right after <body> since g.head() returns a closed <head>.
variant_style_overrides = """<style>
  section.offer-zone.hub-positioning { padding-top: 48px; }
  section.offer-zone.hub-product { padding-top: 64px; }
  .hub-product + .tm-band { padding-top: 48px; }

  /* Remove the decorative red side/top rules the real site still carries
     (sub-page hero left rule, capability-card top rule, comparison-table
     "ours" column left rule) -- explicit request: they read as a generic
     template accent, not something that means anything, the same reason
     the testimonial card's red left border was dropped earlier. Removing
     the rule alone would leave the padding it was making room for as dead
     space, so each one drops its matching padding too instead of just
     hiding the bar. */
  .page-hero .section-inner::before { display: none; }
  .page-hero .section-inner { padding-left: 0; }
  .cap { border-top: none; }
  .cmp-row > .cmp-ours::after { display: none; }
  .cmp-row > .cmp-ours { padding-left: 0; }

  /* Multi-screenshot gallery for "The product" -- 3 across on desktop,
     stacked on narrow screens, each .shot-cap noting live vs. in-development
     so a reader never mistakes an illustrative future screen for a shipped
     feature. */
  .shot-gallery {
    margin-top: 26px; display: grid;
    grid-template-columns: repeat(3, 1fr); gap: 20px;
  }
  .shot-gallery .shot { margin-top: 0; height: 100%; display: flex; flex-direction: column; }
  .shot-gallery .shot img { flex: 1; object-fit: cover; }
  @media (max-width: 900px) { .shot-gallery { grid-template-columns: 1fr; } }

  /* The ICP line ("For Oracle Fusion implementation, QA and release teams
     running...") on every sub-page hero was capped at max-width:86ch --
     roughly 600px -- well short of the page's real ~1200px width, forcing
     an awkward mid-sentence wrap ("...across ERP, / SCM, HCM...") for no
     layout reason. The section it sits in is already width-constrained by
     .section-inner; this cap was redundant on top of that. */
  .icp-line { max-width: none; }
</style>
"""

body = f"""<section class="hero-section" style="padding:0">
  <div class="hero-turn" style="padding-top:64px">
    <div class="section-eyebrow" style="justify-content:center;display:flex;font-size:13px;letter-spacing:.14em;margin-bottom:16px">Oracle Fusion, end to end</div>
    <h1 class="hero-title hero-title-fit">From requirements to go‑live&nbsp;to <strong>every release after it</strong></h1>
    <p class="hub-sub">We turn requirements into FDDs, test your Fusion implementation before it ships, and read every quarterly release so nothing reaches your users unverified.</p>
  </div>
  <div class="hero-preview">{cards}</div>
</section>

<section class="offer-zone hub-positioning" style="background:var(--gray-bg)">
  <div class="section-inner">
    {g.zone("Positioning", "Where this fits", "Most teams already own a scripting tool. The question is what decides which scripts should run.")}
    {lifecycle_comparison_html}
    <p style="margin-top:22px"><a href="{R}approach/" class="inline-link">How it actually works, stage by stage &rarr;</a></p>
  </div>
</section>

<section class="offer-zone hub-product">
  <div class="section-inner">
    {g.zone("The product", "One platform, three screens", "Execution progress today; release impact and FDD generation are the same platform, still being built out.")}
    <div class="shot-gallery">
      <div class="shot-gallery-item">
        <div class="shot">
          <img src="{R}assets/variant-implementation-view.png" alt="Implementation tracking screen showing 534 tests executed, 98.5% pass rate, 89% automation coverage, and eight failures classified as functional issues, config issues, roles and permissions, integration failures or environment issues" />
          <div class="shot-cap"><strong>Implementation Testing.</strong> Live product screen. Figures are representative of a mid-sized Fusion implementation rather than a specific client.</div>
        </div>
      </div>
      <div class="shot-gallery-item">
        <div class="shot">
          <img src="{R}assets/variant-release-view.png" alt="Release impact analysis screen showing 31 new capabilities, 19 enhanced, 1 retiring, and module-level effort" />
          <div class="shot-cap"><strong>Release Validation.</strong> In development &mdash; this screen shows the direction, not a shipped feature.</div>
        </div>
      </div>
      <div class="shot-gallery-item">
        <div class="shot">
          <img src="{R}assets/variant-fdd-view.png" alt="FDD generation screen showing requirement coverage, sections drafted, and sections flagged for SME review" />
          <div class="shot-cap"><strong>FDD Generation.</strong> In development &mdash; this screen shows the direction, not a shipped feature.</div>
        </div>
      </div>
    </div>
  </div>
</section>

{variant_testimonials_html}
{proof_html}
{g.security_teaser(0)}

<section class="stats-band">
  <div class="stats-inner">
    <div><div class="stat-num">1,077</div><div class="stat-label">L3 process areas in the complete Fusion taxonomy &mdash; 98.6% covered</div></div>
    <div><div class="stat-num">125</div><div class="stat-label">Oracle Fusion modules mapped</div></div>
    <div><div class="stat-num">438</div><div class="stat-label">test cases already in our Oracle Fusion knowledge base</div></div>
  </div>
  <div class="stats-note">Counted directly from the platform's own taxonomy, module registry and knowledge base. These are coverage figures, not outcome claims.</div>
</section>

{g.cta("Bring us your next Oracle Fusion milestone",
       "A release, a go-live, or a stack of requirements to turn into an FDD. We'll show you what we'd actually do with it, on a call, inside a week.",
       "Book a working session", DEPTH)}
"""

written = []
written.append(write_page(
    "", DEPTH,
    "Oracle Fusion Delivery, End to End | InfoBeans (draft variant)",
    "Draft variant: FDD generation, implementation testing and quarterly release "
    "validation for Oracle Fusion, framed as one continuous program rather than "
    "leading with testing alone.",
    body, active=None,
))

# ═══════════════════════════ Sub-pages (depth 2) ═══════════════════════════
# Body content copied from pages.py's real sub-pages (that copy was never in
# question -- it's good, established copy). Two changes only: the per-page
# "Client feedback" band is dropped (already covered on this variant's hub;
# explicit instruction), and DEPTH is 2, not 1, so g.page_head/g.zone/g.cta
# below all take DEPTH consistently, matching how pages.py calls them for
# every real sub-page.
SUB_DEPTH = 2

# ── Implementation Testing ──────────────────────────────────────────────
rail = [
    ("trigger", "Initiation", "Implementation reaches the testing phase and the pipeline takes over."),
    ("", "Coverage &amp; Library", "Decides what already exists, pulls matching scripts from our pre-built Oracle test library, and generates only the rest."),
    ("", "Unattended Execution", "Runs the full suite overnight without a person watching it, adjusting as it goes."),
    ("", "Failure Triage", "Root-cause analysis on every failure, classified into a real defect, an environment issue or a mapping issue."),
    ("", "Closure Regression", "Re-runs the affected scripts after fixes and confirms closure, with no manual re-trigger."),
    ("", "Business Sign-off", "Stakeholders review the results and approve."),
    ("result", "Go-Live", "Hassle-free go-live, then hypercare with automated daily checks running against your system."),
]
rail_html = "".join(
    f'<div class="rail-step {cls}"><div class="rail-card"><span class="k">{k}</span><span class="d">{d}</span></div></div>'
    for cls, k, d in rail
)
extras = [
    ("Cross-pillar coverage, including integrations and extensions",
     "ERP, SCM, HCM and Transportation Management are usually tested in silos, so cross-pillar flows and custom integrations get missed. Coverage is planned across them together, in one pass."),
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
impl_body = g.page_head(
    "Implementation Testing",
    "Testing that keeps up with your go-live date",
    "SIT, E2E and UAT across ERP, SCM, HCM and Transportation Management is still scripted and run by hand, one pillar at a time. This takes that over and runs it as one pipeline.",
    _pages.ICP,
) + f"""
<section class="offer-zone">
  <div class="section-inner">
    <div class="rail-layout">
      <div class="rail-left">
        <div class="section-eyebrow">The chain, end to end</div>
        <h2>From the testing phase through to <strong>hypercare</strong></h2>
        <div class="rail-stat" style="margin-bottom:24px;">
          <div class="num">90%</div>
          <div class="label">less time writing test scripts by hand</div>
        </div>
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
    {g.zone("Capabilities", "What is in the platform", "Named capabilities rather than adjectives, so you can check them off against whatever else you are evaluating.")}
    <div class="cap-grid">
      <div class="cap"><div class="cap-h">Prebuilt Oracle test library</div><div class="cap-d">Proven scripts across ERP, SCM, HCM and Transportation Management, reused before anything is generated.</div></div>
      <div class="cap"><div class="cap-h">Test discovery</div><div class="cap-d">Coverage planned against your configured modules and process taxonomy, not a generic checklist.</div></div>
      <div class="cap"><div class="cap-h">Self-healing execution</div><div class="cap-d">A broken locator is rediscovered and the repair proposed, then held for human review before a later run trusts it.</div></div>
      <div class="cap"><div class="cap-h">Record and playback studio</div><div class="cap-d">Capture a flow in the browser, normalise it into reviewable steps, and approve it before it can execute.</div></div>
      <div class="cap"><div class="cap-h">Failure triage</div><div class="cap-d">Failures are classified into mapping issue, environment mismatch, or a real defect, so the report is already sorted.</div></div>
      <div class="cap"><div class="cap-h">Evidence and traceability</div><div class="cap-d">Screenshots, timings and per-step results captured on every run, linked back to the originating requirement.</div></div>
      <div class="cap"><div class="cap-h">Data-driven runs</div><div class="cap-d">One approved flow executed across a table of test data, each row passing or failing on its own.</div></div>
      <div class="cap"><div class="cap-h">Cross-browser playback</div><div class="cap-d">Execution against Chromium, Firefox or WebKit, chosen per run rather than baked into the recorded test.</div></div>
    </div>
  </div>
</section>

{proof_html}
{g.security_teaser(SUB_DEPTH)}

{g.cta("Point it at one pillar and see",
       "Pick the pillar you trust least right now. We will generate and run coverage against it and walk you through what came back.",
       "Set up a pilot run", SUB_DEPTH)}
"""
written.append(write_page(
    "implementation-testing", SUB_DEPTH,
    "Implementation Testing | InfoBeans Fusion Assurance (draft variant)",
    "Unattended Oracle Fusion SIT, E2E and UAT testing across ERP, SCM, HCM and Transportation Management.",
    impl_body, active="implementation-testing",
))

# ── Release Validation ──────────────────────────────────────────────────
release_body = g.page_head(
    "Quarterly Release Validation",
    "A standing process, running every quarter, on its own",
    "Oracle's release cadence is a cycle, not a one-off event. What handles it should be a standing process, not a checklist somebody dusts off four times a year.",
    _pages.ICP,
) + f"""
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
    {g.zone("Grounding", "Why it does not hallucinate a feature that is not in the release")}
    <p class="prose">Release analysis is only useful if it is anchored to the actual document. The platform extracts a structured feature catalogue from the Oracle readiness document at ingestion time, and effort, enablement steps and benefits stay empty unless that document stated them. Nothing is filled in from a model's general knowledge of Oracle.</p>
    <p class="prose">Findings are then checked against your configured module list, so a change to something you do not run does not arrive as an action item. Severity is calibrated by a rules pass, because models inflate severity and a report where everything is critical gets ignored.</p>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {g.zone("Capabilities", "What runs each quarter", "The same named capabilities you would compare against any other Oracle release tool.")}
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

{proof_html}
{g.security_teaser(SUB_DEPTH)}

{g.cta("Use your next release as the test",
       "Send us the readiness document for the release you are preparing for. We will return the impact analysis and you can judge it against what your own team found.",
       "Send us a release document", SUB_DEPTH)}
"""
written.append(write_page(
    "release-validation", SUB_DEPTH,
    "Quarterly Release Validation | InfoBeans Fusion Assurance (draft variant)",
    "Reads each Oracle Fusion release, maps impact to your configured modules and runs the regression unattended.",
    release_body, active="release-validation",
))

# ── FDD Generation ───────────────────────────────────────────────────────
fdd_body = g.page_head(
    "FDD Generation",
    "The same FDD, a review cycle instead of a drafting cycle",
    "A design document either starts as a blank page and gets filled in by hand, or it starts as a structured first draft that already cites the requirements it came from.",
    _pages.ICP,
) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {g.zone("Both ways", "The same document, produced two ways")}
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
    <div class="modeled-note" style="text-align:left;margin-left:0">Around fourteen days of elapsed drafting time down to around two is the 85% above. Both figures are modeled against a representative document set, not a measured client outcome. <a href="../../resources/#methodology">See the methodology.</a></div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {g.zone("Capabilities", "What is in the generator", "The same named-capability view as the other two offerings, so the three pages compare like for like.")}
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
    {g.zone("The part that matters", "The SME reviews, rather than redrafts")}
    <p class="prose">The difference is not that a document appears faster. It is where your SME enters the process. Reviewing a structured draft that already cites its requirements is a different job from writing one from a blank page, and it is the job SMEs are actually scarce for.</p>
    <p class="prose">Output formats are Word, Excel and PDF, on your own templates. Role and report references are resolved against a verified catalogue rather than generated, so the document does not cite an Oracle report that does not exist.</p>
  </div>
</section>

{proof_html}
{g.security_teaser(SUB_DEPTH)}

{g.cta("Give it a requirement set you have already written",
       "The fastest way to judge this is against an FDD your team produced by hand. Send one requirement set and compare the draft to what you wrote.",
       "Compare against your own FDD", SUB_DEPTH)}
"""
written.append(write_page(
    "fdd-generation", SUB_DEPTH,
    "FDD Generation | InfoBeans Fusion Assurance (draft variant)",
    "Functional Design Document generation for Oracle Fusion, traceable to requirements and built on your own templates.",
    fdd_body, active="fdd-generation",
))

for w in written:
    print("wrote", os.path.relpath(w, g.HERE))
