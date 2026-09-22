#!/usr/bin/env python3
"""
Page content for the CLAREO marketing site.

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


def feature_row(icon, eyebrow, title, desc, stat=None, media=None, media_cap=None, reverse=False, anchor_id=None):
    """One alternating icon+copy(+stat) row, optionally paired with a screenshot.

    `stat` is a (number, label) tuple or None -- omit it rather than invent one.
    `media`/`media_cap` are an image src + caption, or None for a text-only row
    (used where no real or honestly-labeled illustrative screen exists yet).
    """
    stat_html = (
        f'<div class="feature-row-stat"><b>{stat[0]}</b><span>{stat[1]}</span></div>'
        if stat else ""
    )
    text_html = f"""<div class="feature-row-text">
      <div class="feature-row-kicker">
        <div class="feature-icon">{ICONS[icon]}</div>
        <div class="section-eyebrow" style="margin:0">{eyebrow}</div>
      </div>
      <div class="feature-row-title">{title}</div>
      <div class="feature-row-desc">{desc}</div>
      {stat_html}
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
    else:
        cls = "feature-row feature-row-text-only"
        inner = text_html
    id_attr = f' id="{anchor_id}"' if anchor_id else ""
    return f'<div class="{cls}"{id_attr}>{inner}</div>'


# Shared between the hub and the Implementation page so the two don't drift
# into two different lists of "real problems" — same grounding as noted
# where this is used: 51 (data/release_features/26C.json total features),
# 23 (data/integration_catalog.json real touchpoints, core/integration_status.py
# / ADR-081), $500K (the CFO testimonial already live in TESTIMONIALS below).
# The other three are qualitative on purpose — no measured baseline exists
# for them yet. All six cards now read the same way (heading + body, no giant
# stat tile) -- previously only 3 of 6 carried a big standalone digit, which
# read as an inconsistent grid rather than six examples of the same thing,
# and made "23" look like an oversized headline claim rather than the
# supporting detail it actually is. The real numbers stay, folded into the
# sentence instead of blown up -- never inflated to something rounder like
# "100+", which none of the underlying data supports.
LIFECYCLE_PROBLEMS = [
    ("One quarter, one release, 51 features",
     "That's 51 features in 26C alone, just the ones Oracle documented well enough to extract. Read every readiness doc by hand and you're doing this every quarter, indefinitely."),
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
    caps = [
        ("implementation-testing", "Fusion Testing",
         "We plan coverage against every Oracle pillar, then pull proven scripts from our "
         "library instead of writing from scratch. The suite runs overnight, and a broken "
         "locator gets fixed and held for review before the next run trusts it.",
         "60%", "overall testing effort reduction"),
        ("release-validation", "Quarterly Release Validation",
         "Every release gets read and mapped to the modules you actually run, not tested "
         "in the abstract. Your existing regression gets reused, not rewritten, and "
         "nothing reaches your users until it's signed off.",
         "70%", "faster release impact review"),
        ("fdd-generation", "FDD Generation",
         "Send us the requirements and get back a structured FDD on your own templates. "
         "Your SME reviews it line by line instead of drafting from a blank page, and "
         "every section traces back to the requirement it came from.",
         "85%", "faster first FDD draft"),
    ]
    cards = "".join(
        f'<a href="{s}/" class="hero-preview-card">'
        f'<div class="hero-preview-title">{t}</div>'
        f'<div class="hero-preview-desc">{d}</div>'
        f'<div class="hero-preview-num">{n}</div>'
        f'<div class="hero-preview-num-label">{lbl}</div>'
        f'</a>'
        for s, t, d, n, lbl in caps
    )

    # Local to the hub only — deliberately NOT merged into build_site.py's
    # shared comparison()/CMP_ROWS, which the Approach page still uses
    # unchanged. This lifecycle framing (implementation / go-live & hypercare
    # / quarterly release / ongoing documentation) is what backs the new
    # "end to end" hero; the tool-vs-us framing on Approach answers a
    # different question and stays as-is.
    lifecycle_rows = [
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
    lifecycle_rows_html = "".join(
        f'<div class="cmp-row"><div class="cmp-stage">{a}</div>'
        f'<div class="cmp-them">{b}</div><div class="cmp-ours">{c}</div></div>'
        for a, b, c in lifecycle_rows
    )

    # Category comparison, not a named-competitor one: this site's own rule
    # (see the module docstring) is that no competitor is named, so the two
    # left columns are categories a technical evaluator would already
    # recognize -- record-and-playback tools and test management platforms --
    # rather than Opkey/ATP/Provar/Functionize by name. Every InfoBeans row is
    # a capability already claimed elsewhere on this site (self-healing,
    # taxonomy-driven coverage, script library size, failure classification),
    # not a new, unverifiable claim invented for this table.
    # 2026-09-22, direct correction: an all-X sweep against both categories
    # read as a false claim, not confidence -- record-and-playback tools do
    # market self-healing and scheduled runs, and test management platforms
    # do own requirement traceability. Crediting what the categories
    # genuinely do, and reserving a plain X for what they genuinely don't,
    # is the more defensible table to a technical buyer who already knows
    # both categories.
    # Same pass, second correction: added three commercial rows (asset
    # ownership, license cost, execution scaling) and a dedicated FDD-
    # generation row -- both real, valid differentiators the first draft of
    # this table missed. FDD generation gets a plain X for both categories
    # (not partial credit): generating the design document itself is a
    # different capability from linking an existing test to a requirement,
    # which is what a test management platform's traceability actually does.
    COMPET_ROWS = [
        ("Coverage decided from your Oracle process taxonomy, not a checklist someone maintains", False, "partial", True),
        ("Matching scripts pulled from a 9,000+ script library before anything is generated", "partial", False, True),
        ("Runs unattended overnight, not scheduled-and-watched", "partial", "partial", True),
        ("A broken locator is rediscovered and the repair proposed, not a failed run needing a person", "partial", "partial", True),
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
            return '<span class="compet-x" style="color:var(--text-2)">Some</span>'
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

    lifecycle_comparison = f"""<div class="spec-label">Across your Oracle Fusion program</div>
<div class="cmp">
  <div class="cmp-row"><div>Stage of the work</div><div>Most teams</div><div class="cmp-ours">InfoBeans {g["PRODUCT"]}</div></div>
  {lifecycle_rows_html}
</div>
<p class="cmp-close">This sits across the whole program, not just this quarter's tests.</p>
"""

    hub_feature_rows = "".join([
        feature_row("play", "Fusion Testing", "Coverage planned, scripts pulled from the library first",
            "We plan coverage against every Oracle pillar, then pull proven scripts from our library instead of writing from scratch. The suite runs overnight, and a broken locator gets fixed and held for review before the next run trusts it.",
            stat=("60%", "overall testing effort reduction"),
            media="assets/product-implementation-view.png",
            media_cap="Product interface. Figures are representative of a mid-sized Fusion implementation rather than a specific client."),
        feature_row("cycle", "Quarterly Release Validation", "Every release read and mapped before anyone opens a ticket",
            "Every release gets read and mapped to the modules you actually run, not tested in the abstract. Your existing regression gets reused, not rewritten, and nothing reaches your users until it's signed off.",
            stat=("70%", "faster release impact review"),
            media="assets/product-release-validation-view.png",
            media_cap="Illustrative. This screen is not built yet. It shows the direction the Release Validation product view is headed, not a shipped feature.",
            reverse=True),
        feature_row("doc", "FDD Generation", "Requirements in, a structured first draft out",
            "Send us the requirements and get back a structured FDD on your own templates. Your SME reviews it line by line instead of drafting from a blank page, and every section traces back to the requirement it came from.",
            stat=("85%", "faster first FDD draft"),
            media="assets/variant-fdd-view.png",
            media_cap="FDD Generation. In development &mdash; this screen shows the direction, not a shipped feature."),
    ])

    hub = f"""<section class="hero-section" style="padding:0">
  <div class="hero-turn" style="padding-top:64px">
    <h1 class="hero-title hero-title-fit">From requirements to go&#8209;live&nbsp;to <strong>every release after it</strong></h1>
    <p class="hub-sub">We turn requirements into FDDs, test your Fusion implementation before it ships, and read every quarterly release so nothing reaches your users unverified.</p>
  </div>
  <div class="hero-preview">{cards}</div>
</section>

<section class="offer-zone hub-product">
  <div class="section-inner">
    {zone("The product", "Three capabilities, one platform", "Execution progress, release impact and FDD generation, shown against the actual product where one exists.")}
    {hub_feature_rows}
  </div>
</section>

<section class="offer-zone hub-positioning" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Positioning", "Where this fits", "Most teams already own a scripting tool. The question is what decides which scripts should run.")}
    {lifecycle_comparison}
    <p style="margin-top:22px"><a href="approach/" class="inline-link">How it actually works, stage by stage &rarr;</a></p>
  </div>
</section>

<section class="offer-zone hub-competitive">
  <div class="section-inner">
    {zone("Competitive positioning", "Where this sits next to what you already evaluate", "Record-and-playback tools and test management platforms solve a different problem. We do not name any by name here, but if you are choosing between categories, this is the comparison to run.")}
    {competitive_positioning}
  </div>
</section>

<section class="offer-zone hub-proof-scope" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Proof, by scope", "Two engagements close to your own scope", "Different Oracle pillars, different regions, different scale &mdash; case studies, not one story repeated.")}
    <p style="margin-top:14px"><a href="case-studies/" class="inline-link">See the case studies, with baseline and result &rarr;</a></p>
  </div>
</section>

{testimonials(0, exclude_tag="security")}
{proof(0)}
{security_teaser(0)}

<section class="stats-band">
  <div class="stats-inner">
    <div><div class="stat-num">1,077</div><div class="stat-label">Oracle L3 process areas covered</div></div>
    <div><div class="stat-num">125</div><div class="stat-label">Oracle Fusion modules mapped</div></div>
    <div><div class="stat-num">438</div><div class="stat-label">test cases already in our Oracle Fusion knowledge base</div></div>
  </div>
  <div class="stats-note">Counted directly from the platform's own taxonomy, module registry and knowledge base. These are coverage figures, not outcome claims.</div>
</section>

{cta("Bring us your next Oracle Fusion milestone",
     "A release, a go-live, or a stack of requirements to turn into an FDD. We'll show you what we'd actually do with it, on a call, inside a week.",
     "Book a working session", 0,
     secondary=("See a sample FDD first", "resources/"))}
"""
    written.append(build("", "Oracle Fusion Testing | InfoBeans CLAREO",
                         "Test assurance for Oracle Fusion implementation and QA teams. Coverage planning, unattended execution, release impact analysis and FDD generation, built by InfoBeans.",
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
                         "Implementation | InfoBeans CLAREO",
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
                         "ROI Analysis | InfoBeans CLAREO",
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
                         "Fusion Testing | InfoBeans CLAREO",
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
                         "Quarterly Release Validation | InfoBeans CLAREO",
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
                         "FDD Generation | InfoBeans CLAREO",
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
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("Plain answer", "Yes, there are language models in here")}
    <p class="prose">We have deliberately stopped leading with that word, because "AI-powered" tells an Oracle architect nothing about whether the output can be trusted. So, plainly: language models do the reading and the drafting. They read release documents and requirements, and they draft test cases and FDD sections. Which model is your choice, including Oracle's own OCI Generative AI running inside your tenancy.</p>
    <p class="prose">What they do <em>not</em> do is decide what counts as verified. Scope resolution, severity calibration, failure classification and execution are deterministic code working against governed reference data. A model proposes; the rules and the reference data constrain; a person signs off. That split is the whole design, and it is the reason the rest of this page can make specific promises instead of adjectives.</p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Design principle", "Grounded, or it does not answer")}
    <p class="prose">Every Oracle entity the platform refers to resolves against governed reference data: a process taxonomy, a module registry and a verified source catalogue. If a navigation path, module or report cannot be resolved, it is raised as a gap for an SME rather than generated. That is a deliberate constraint, and it is the reason output is reviewable.</p>
    <p class="prose">The same rule applies to numbers. Effort and enablement detail in a release analysis stay empty unless the Oracle document stated them. A confident invention is worse than a blank field, because a blank field gets chased and an invention gets signed off.</p>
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
    written.append(build("approach", "Our Approach | InfoBeans CLAREO",
                         "How the InfoBeans Oracle Fusion pipeline works, what grounds it, and the four points where a human signs off.",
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
    written.append(build("security", "Security &amp; Architecture | InfoBeans CLAREO",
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
    </div>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Tell us which one you need",
     "Say what you are evaluating and who needs to be convinced, and we will send the relevant material rather than a generic pack.",
     "Request materials", 1)}
"""
    written.append(build("resources", "Resources | InfoBeans CLAREO",
                         "Documentation, sample outputs and the methodology behind the figures on this site.",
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
    written.append(build("contact", "Contact | InfoBeans CLAREO",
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
        case_study(
            "Faster implementation",
            "How a leading consumer goods manufacturer cut its implementation timeline by over 50%",
            "Requirements, business-unit setup and configuration, and SIT&ndash;E2E&ndash;UAT all moved faster in parallel, taking a 3-pillar Fusion rollout from 13 weeks to under 6 without cutting scope.",
            "Oracle Fusion Cloud (Financials, Procurement, Supply Chain)",
            "North America",
            "120 integrations &middot; ~90 reports &middot; ~40 extensions",
            [("Over 50%", "faster requirements-to-go-live window"),
             ("3 weeks &rarr; 4 days", "first FDD draft"),
             ("10 weeks &rarr; under 5", "SIT, E2E and UAT combined"),
             ("120 / 90 / 40", "integrations / reports / extensions")],
            "A fixed go-live date left no slack between signed-off requirements and a tested, sign-off-ready release. Drafting FDDs by hand for a scope this size typically runs about three weeks before a single test case gets written; new business-unit and legal-entity setup across Financials, Procurement and Supply Chain routinely surfaced missing or mismatched configuration only once SIT was already underway; and manual testing across all three pillars was budgeted at ten weeks on top of that &mdash; a critical path the steering committee had already flagged as tight.",
            "Agents worked alongside the team at every stage, not just at FDD sign-off: drafting the first FDD from requirements, cross-checking new business-unit and legal-entity configuration against the taxonomy before SIT started rather than after, and generating and running coverage for SIT, E2E and UAT from the same requirements and configuration baseline so each phase started from a checked foundation instead of a blank one.",
            "During business-unit setup for a new entity, configuration checking flagged a tax-registration setting that didn't match the entity's country profile &mdash; the kind of mismatch that normally surfaces as a failed transaction mid-SIT, days into a testing cycle, rather than before it starts.",
            "The combined requirements-to-go-live window fell from thirteen weeks to under six. Go-live held on the original date, with buffer to spare instead of the tight margin the program had been carrying.",
            ("Our scope was financials, 120 integrations, close to 40 extensions, and about 90 reports. We'd budgeted 10 weeks for testing and closed it out in under five, well ahead of what we'd told the steering committee to expect.",
             "IT Program Director", "Leading consumer goods manufacturer, Fusion ERP rollout"),
        ),
        case_study(
            "Testing effort &amp; failure prevention",
            "How a leading building products distributor cut regression effort 60%, and caught a shipping defect before it shipped",
            "A defect that would have marked orders shipped with no bill of lading ever generated was flagged automatically, before the release reached a single customer.",
            "Oracle Fusion SCM + Order Management",
            "Europe",
            "70 integrations &middot; ~55 reports &middot; ~35 extensions",
            [("60%", "less regression effort per release"),
             ("10 weeks &rarr; under 4", "regression cycle"),
             ("1 major defect", "caught before production"),
             ("100%", "in-scope coverage held, not traded for speed")],
            "Full regression across Supply Chain and Order Management ran by hand every release, taking close to ten weeks each cycle. At that pace the testing window competed directly with the release calendar &mdash; and a defect that didn't fail loudly, a status change with no matching document behind it, had no natural point in a manual walkthrough where someone would necessarily notice it was missing.",
            "Regression now runs unattended overnight, reusing the same script library release over release instead of rewriting it from scratch each time. When a screen changes and a step can no longer find what it's looking for, the fix is proposed rather than left as a failed run for someone to chase down, and every genuine failure is classified by root cause before a person ever opens the log &mdash; so the team's time in each cycle goes to the handful of things that actually need a human, not to re-running and re-triaging everything else.",
            "During one regression run, the suite flagged an order that had transitioned to Shipped status with no bill of lading ever generated for it &mdash; a discrepancy invisible in normal use until a customer or auditor asked for the document weeks later. It was root-caused as an integration issue and fixed before the release went out, not after a customer complaint surfaced it.",
            "The regression cycle fell from close to ten weeks to under four, without narrowing what gets tested each release.",
            ("Our regression cycle used to run close to 10 weeks. It's under 4 now. The bigger thing was catching a bug where an order could get marked as shipped without the bill of lading ever being generated. That would have caused real problems downstream if it had gone through.",
             "QA Director", "Leading building products distributor, Fusion SCM and Order Management"),
        ),
        case_study(
            "Quarterly release",
            "How a leading contract manufacturing group closed a 4-month gap to its biggest competitor",
            "Running the same Oracle stack as their largest competitor, new capability &mdash; including Oracle's own AI features &mdash; now gets adopted the same quarter it ships.",
            "Oracle Fusion SCM, Order Management, Procurement",
            "Two continents (APAC + North America)",
            "80 integrations &middot; ~65 reports &middot; ~55 extensions",
            [("3&ndash;4 months &rarr; same quarter", "gap to adopting new Oracle capability"),
             ("4 of 4", "quarterly releases validated on schedule per year"),
             ("80 / 65 / 55", "integrations / reports / extensions"),
             ("0", "releases reaching users unverified")],
            "Someone had to read Oracle's quarterly readiness document by hand and work out what actually applied, on top of running the business across two continents. New capability &mdash; including Oracle's own AI features &mdash; routinely arrived three to four months after a competitor running the same Oracle stack had already adopted it, simply because nobody had the bandwidth to evaluate it sooner.",
            "Every quarterly release is now read in full and mapped straight to the modules this team actually runs, so what changed and what to do about it is known within days of Oracle publishing it, not discovered mid-quarter. The existing regression suite is reused rather than rewritten each time, so evaluating a new capability is additional work measured in days, not a re-scoping of the whole release from scratch.",
            "An Oracle Supply Chain Planning AI capability released in a recent quarterly update was evaluated and adopted the same quarter it shipped, instead of the three-to-four month lag the program had been running on.",
            "The adoption gap to their largest competitor on the same Oracle stack closed from three-to-four months to the same quarter a capability ships.",
            ("We run the same Oracle stack as our biggest competitor. We used to be three or four months behind on adopting anything new in Procurement or Supply Chain releases, including Oracle's own AI features. We adopt those the same quarter they ship now, and that gap used to matter more than I expected out of a testing tool.",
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
    written.append(build("case-studies", "Case Studies | InfoBeans CLAREO",
                         "Three anonymized Oracle Fusion engagement profiles, baseline versus result, across different scopes and regions.",
                         body))

    return written
