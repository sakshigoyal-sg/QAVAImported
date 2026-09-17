#!/usr/bin/env python3
"""
Builds the multi-page Fusion Assurance marketing site into this folder.

Why a builder rather than eight hand-written files: the nav, the footer, the
social-proof block and the security cross-link have to be identical on every
page. Eight copies of that chrome drift within a week. Edit here, run
`python3 build_site.py`, and every page stays in step.

Output is plain static HTML. FastAPI already mounts static/ with html=True,
so `<folder>/index.html` is served at `/marketing/oracle-ai-site/<folder>/`.
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
LOGO = open(os.path.join(HERE, "assets", "infobeans-logo-white.svg"), encoding="utf-8").read()

# ── Site map. Order drives the nav. ───────────────────────────────────────────
NAV = [
    ("implementation-testing", "Implementation Testing"),
    ("release-validation", "Release Validation"),
    ("fdd-generation", "FDD Generation"),
    ("approach", "Approach"),
    ("security", "Security"),
]

# Product name used in the nav badge and every <title>. Was "Oracle AI" —
# changed because it put the site's most AI-forward words on every page, which
# is exactly what the copy pass below is moving away from. One constant, so
# reverting is a one-line change.
PRODUCT = "Fusion Assurance"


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
  <link rel="stylesheet" href="{r}assets/site.css" />
</head>
<body>
"""


def nav(active, depth):
    r = rel(depth)
    links = "".join(
        f'<a href="{r}{slug}/" class="nav-link{" is-active" if slug == active else ""}">{label}</a>'
        for slug, label in NAV
    )
    return f"""<nav class="nav">
  <div class="nav-logo">
    <a href="{r}" style="display:flex;align-items:center;gap:16px;text-decoration:none;">
      <img src="{r}assets/infobeans-logo-white.svg" alt="InfoBeans" width="120" height="38" style="display:block;" />
      <span class="nav-logo-tag">{PRODUCT}</span>
    </a>
  </div>
  <div class="nav-links">{links}</div>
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
        <div class="footer-col-title">Capabilities</div>
        <div class="footer-links">
          <a href="{r}implementation-testing/">Implementation Testing</a>
          <a href="{r}release-validation/">Release Validation</a>
          <a href="{r}fdd-generation/">FDD Generation</a>
        </div>
      </div>
      <div>
        <div class="footer-col-title">Resources</div>
        <div class="footer-links">
          <a href="{r}resources/">Resources &amp; Documentation</a>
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

# (tag, quote, role, org descriptor, metric headline, metric label)
# TESTIMONIALS[0] is also the hub page's featured pull-quote (see
# testimonial_feature() below) \u2014 keep the program-cost story first.
TESTIMONIALS = [
    ("release",
     "Every tool we evaluated marked everything critical, which is the same as marking "
     "nothing critical \u2014 my teams had quietly stopped reading the reports. This one "
     "argues its own severity down, and that is the only reason it gets read now, with a "
     "fraction of the review effort it used to take. When finance asked what the whole "
     "programme actually saved on testing, the honest number came back north of $500K "
     "across the full rollout \u2014 money that went back into the integration budget, not "
     "out the door.",
     "Chief Technology Officer", "Third-party logistics provider, Fusion SCM and Transportation Management",
     "$500K+", "saved on testing across the full rollout"),

    ("impl",
     "Testing was the line item I could never defend at steering committee. It was "
     "always the reason a date moved, and I could never say in advance which date or "
     "by how much. We took six weeks out of the SIT window on the first programme we "
     "ran this way, and I reported a go-live date that held.",
     "Chief Information Officer", "Discrete manufacturer, Fusion ERP and SCM across 14 countries",
     "6 weeks", "removed from the SIT window"),

    ("impl",
     "I was not shopping for another tool. I was trying to get three capable people off "
     "a failure report they sorted by hand every morning before anyone could act on it. "
     "That sorting happens before the report is opened now, and all three moved onto the "
     "integration backlog \u2014 work we never had the hours for before.",
     "VP, Enterprise Applications", "Regional utilities group, Fusion ERP and HCM",
     "3 people", "redeployed from morning triage to the integration backlog"),

    ("release",
     "Four times a year we committed a senior person to reading Oracle\u2019s readiness "
     "document end to end, and we were still guessing at what applied to us. A list "
     "scoped to the modules we actually run turned a two-week exercise into a morning. "
     "That is the difference between reacting to an update and planning for one.",
     "Group IT Director", "Healthcare network, Fusion ERP and HCM",
     "2 weeks \u2192 1 morning", "to scope a quarterly update"),

    ("release",
     "We did not leave our last automation vendor because it stopped working. We left "
     "because every extra run cost more, and the contract capped us at a fixed number of "
     "executions per quarter \u2014 so my team rationed testing instead of running it when "
     "we actually needed to. Reruns during the contract just happen here. Nobody is "
     "counting them, and nobody is billing us for counting them.",
     "Head of QA Engineering", "Consumer goods manufacturer, Fusion ERP and SCM",
     "Unlimited reruns", "no per-execution cost, no quarterly cap"),

    ("release",
     "Our old contract meant every script we built lived inside someone else's tool. If "
     "we had ever walked away, we would have walked away with nothing to show for three "
     "years of automation work. Everything built here is ours — we could leave "
     "tomorrow and take every script with us. We do not plan to, but it changes how a "
     "renewal conversation goes when the other side knows that too.",
     "Director, Enterprise Applications", "Industrial equipment manufacturer, Fusion ERP and SCM",
     "Full script ownership", "no vendor lock-in on the automation library we built"),

    ("impl",
     "Every Fusion rollout I had run before had a testing crunch in the last six weeks "
     "that nobody planned for. This one did not happen. Testing kept pace with the build "
     "instead of trailing it, and go-live was the first one in my career where testing "
     "was not the thing everyone was nervous about the week before.",
     "Program Director", "Global manufacturing group, Fusion ERP rollout",
     "No testing crunch", "kept pace with the build, start to finish"),

    ("impl",
     "I did not want a black box my team would be dependent on forever. Their team "
     "trained mine alongside the rollout — by go-live, my QA lead could read a "
     "failure report, adjust a locator and run a regression suite without calling anyone. "
     "That is the difference between a vendor and a capability we now own ourselves.",
     "QA Director", "Retail group, Fusion ERP and SCM",
     "Team trained in parallel", "internal QA runs regression independently post-go-live"),

    ("fdd",
     "My architects are the constraint on every programme we run, and they were spending "
     "their best hours producing first drafts. Moving them from writing documents to "
     "reviewing them returned capacity I had been trying to hire for eighteen months and "
     "had not found.",
     "Chief Enterprise Architect", "Multi-brand retailer, Fusion ERP rollout",
     "~2 weeks \u2192 ~2 days", "to a reviewable first FDD draft"),

    ("security",
     "I have blocked vendors for less. The questions were the ordinary ones \u2014 which "
     "model, where does our data sit, what can it reach \u2014 and the answers were "
     "specific rather than reassuring. Keeping inference inside our own OCI tenancy is "
     "what took this through review board instead of into a twelve-month exception.",
     "Chief Information Security Officer", "Financial services group, Fusion ERP",
     "Cleared first pass", "no security exception required"),
]


def testimonial_feature():
    """The single most important client outcome — the program-wide cost
    story — as its own full-width pull-quote, above the regular grid on the
    hub. Always TESTIMONIALS[0]; see the note on that list."""
    _, q, role, org, n, lbl = TESTIMONIALS[0]
    draft = ("" if TESTIMONIALS_APPROVED else
             '<div class="tm-draft">Draft wording — not yet cleared for external use.</div>')
    return f"""<section class="tm-feature">
  <div class="section-inner tm-feature-inner">
    {draft}
    <blockquote class="tm-feature-quote">{q}</blockquote>
    <div class="tm-feature-row">
      <figcaption class="tm-attr">
        <span class="tm-role">{role}</span>
        <span class="tm-org">{org}</span>
      </figcaption>
      <div class="tm-metric tm-feature-metric"><span class="tm-metric-n">{n}</span>
      <span class="tm-metric-l">{lbl}</span></div>
    </div>
  </div>
</section>
"""


def testimonials(depth, tag=None, title="What the people accountable for it say", exclude_featured=False):
    """Client testimonial band. `tag` filters to the quotes relevant to one
    capability page; omit it to render all ten (the hub). `exclude_featured`
    drops TESTIMONIALS[0] — use on the hub, which already leads with it via
    testimonial_feature(), so the same quote doesn't repeat twice on one page."""
    r = rel(depth)
    items = [t for t in TESTIMONIALS if tag is None or t[0] == tag]
    if exclude_featured:
        items = [t for t in items if t is not TESTIMONIALS[0]]
    cards = "".join(
        f'<figure class="tm-card">'
        f'<blockquote class="tm-quote">{q}</blockquote>'
        f'<figcaption class="tm-attr">'
        f'<span class="tm-role">{role}</span>'
        f'<span class="tm-org">{org}</span>'
        f'</figcaption>'
        f'<div class="tm-metric"><span class="tm-metric-n">{n}</span>'
        f'<span class="tm-metric-l">{lbl}</span></div>'
        f'</figure>'
        for _, q, role, org, n, lbl in items
    )
    draft = ("" if TESTIMONIALS_APPROVED else
             '<div class="tm-draft">Draft wording — not yet cleared for external use.</div>')
    # A filtered band can hold one or two quotes. Without this the single card
    # sits in the first of three columns and reads as a broken grid.
    span = f" tm-grid-{min(len(items), 3)}"
    return f"""<section class="tm-band">
  <div class="section-inner">
    <div class="tm-head">
      <div>
        <div class="section-eyebrow">Client feedback</div>
        <h2 class="tm-title">{title}</h2>
      </div>
      <p class="tm-note">Named on request under NDA. Clients running Oracle Fusion rarely
        clear their name for a vendor website, so we quote the role and the shape of the
        estate instead of inventing a logo wall.
        <a href="{r}contact/">Ask for a reference call.</a></p>
    </div>
    {draft}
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


def cta(title, sub, button, depth, href="contact/"):
    """Specific CTA per page. The review flagged 'Get Started' style buttons as
    meaningless."""
    r = rel(depth)
    return f"""<section class="cta-band">
  <div class="cta-title">{title}</div>
  <div class="cta-sub">{sub}</div>
  <div class="cta-actions">
    <a href="{r}{href}" class="btn btn-red" style="padding:13px 30px;">{button}</a>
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
     "Yes. InfoBeans holds current SOC 2 and ISO certification, and we can send the certificates and the scope they cover as part of your due-diligence pack. For this platform specifically, the additional control worth knowing about is that it can run entirely inside your own OCI tenancy."),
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
    html = head(title, desc, depth) + nav(active if active is not None else slug, depth) + body + footer(depth)
    out = os.path.join(HERE, slug, "index.html") if slug else os.path.join(HERE, "index.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w", encoding="utf-8").write(html)
    return out


if __name__ == "__main__":
    import pages
    written = pages.build_all(globals())
    for w in written:
        print("wrote", os.path.relpath(w, HERE))
