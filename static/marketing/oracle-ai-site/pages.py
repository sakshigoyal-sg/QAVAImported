#!/usr/bin/env python3
"""
Page content for the QAVA marketing site.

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

LINE_ICONS = {}  # populated from build_site.py's LINE_ICONS in build_all()

ICP = ("For Oracle Fusion implementation, QA and release teams running SIT, UAT "
       "and quarterly regression across ERP, SCM, HCM and Transportation Management.")

def library_proof_strip():
    """The 6,800+ automation-library figure, shared across every phase page
    (Fusion Testing, Release Validation, FDD Generation, Implementation)
    rather than restated per-page, since it is one fact about the platform's
    asset base, not a per-phase measurement. 2026-11-25: was two separate
    stats (9,000+ "strong script library" / 3,000+ "automated test scripts,
    ready to run") -- read as two different claims about two different
    things when it is one script count. Collapsed to one number everywhere
    the site states a script count (also pages.py's "library" visual and
    the comparison-page copy below)."""
    return """<div class="lib-proof-strip">
  <div class="lib-proof-item"><span class="n">6,800+</span><span class="l">scripts, automated and ready to use</span></div>
</div>"""


# ── Capability bento + mini visuals (2026-09-25) ───────────────────────────
# Replaces both the flat `.cap-grid` card wall and the short-lived
# cap_carousel() (direct feedback on the carousel: "typical Claude design,
# redo this creatively"). A bento grid of mixed 1- and 2-column tiles, where
# the headline capabilities carry a small drawn UI sketch (VIZ below)
# instead of a paragraph alone, and the rest carry a line icon. The sketches
# are schematic on purpose -- a few shapes and at most a word or two, never a
# fake screenshot with invented figures -- so they read as "what this does"
# rather than as a product screen claiming specific numbers.
#
# Drawn in a 320x150 box. Classes (site.css `.vz`): .l = neutral line,
# .r = red line, .k = charcoal line, .f = white card fill, .fr = red-tint
# fill, .h1-.h3 = heat tints, .t/.tr/.tk = small text.
VIZ = {
    "fdd": """
<rect class="f l" x="14" y="20" width="104" height="28" rx="5"/><text class="t" x="28" y="38">REQ-014</text>
<rect class="f l" x="14" y="62" width="104" height="28" rx="5"/><text class="t" x="28" y="80">REQ-022</text>
<rect class="f l" x="14" y="104" width="104" height="28" rx="5"/><text class="t" x="28" y="122">REQ-031</text>
<path class="r dash" d="M118 34 C158 34 158 36 196 36"/><path class="r dash" d="M118 76 C158 76 158 76 196 76"/><path class="r dash" d="M118 118 C158 118 158 114 196 114"/>
<rect class="f l" x="196" y="12" width="110" height="128" rx="5"/>
<path class="r w3" d="M210 36h36"/><path class="l" d="M210 48h80M210 57h64"/>
<path class="r w3" d="M210 76h30"/><path class="l" d="M210 88h80M210 97h56"/>
<path class="r w3" d="M210 114h40"/><path class="l" d="M210 126h72"/>""",
    "config": """
<rect class="f l" x="14" y="14" width="292" height="122" rx="5"/>
<path class="l" d="M14 38h292M110 14v122M210 14v122"/>
<text class="tk" x="26" y="30">Setting</text><text class="tk" x="122" y="30">Workbook</text><text class="tk" x="222" y="30">Pattern</text>
<path class="l" d="M26 56h60M122 56h60M222 56h56M26 78h52M122 78h66M222 78h60"/>
<rect class="fr" x="15" y="89" width="290" height="24"/><path class="r" d="M15 89h290M15 113h290"/>
<path class="r w3" d="M26 101h56M122 101h48"/><circle class="r" cx="234" cy="101" r="7"/><path class="r" d="M234 97v4M234 104.5v.5"/><text class="tr" x="248" y="105">Gap</text>
<path class="l" d="M26 124h44M122 124h60M222 124h50"/>""",
    "impact": """
<text class="t" x="14" y="37">GL</text><text class="t" x="14" y="63">AP</text><text class="t" x="14" y="89">PO</text><text class="t" x="14" y="115">HCM</text>
""" + "".join(
        f'<rect class="{c}" x="{52 + j * 42}" y="{24 + i * 26}" width="36" height="20" rx="3"/>'
        for i, row in enumerate([["h3", "h1", "h0", "h2", "h0", "h1"], ["h1", "h2", "h3", "h0", "h1", "h0"],
                                 ["h0", "h1", "h1", "h3", "h2", "h0"], ["h2", "h0", "h1", "h1", "h0", "h3"]])
        for j, c in enumerate(row)),
    "estimate": "".join(
        f'<rect class="f l" x="{30 + k * 72}" y="{130 - hb}" width="22" height="{hb}" rx="2"/>'
        f'<rect class="fr r" x="{56 + k * 72}" y="{130 - ha}" width="22" height="{ha}" rx="2"/>'
        for k, (hb, ha) in enumerate([(96, 40), (78, 30), (110, 48), (64, 26)])) + '<path class="l" d="M16 130h290"/>',
    "suite": """
<rect class="f l" x="20" y="20" width="280" height="28" rx="5"/><text class="t" x="34" y="38">Full regression suite</text>
<rect class="f l" x="60" y="61" width="200" height="28" rx="5"/><text class="t" x="74" y="79">Predicted at risk</text>
<rect class="fr r" x="100" y="102" width="120" height="28" rx="5"/><text class="tr" x="114" y="120">Approved to run</text>
<path class="l dash" d="M20 48l40 13M300 48l-40 13M60 89l40 13M260 89l-40 13"/>""",
    "library": """
<rect class="f l" x="40" y="42" width="130" height="86" rx="6"/><rect class="f l" x="28" y="32" width="130" height="86" rx="6"/><rect class="f k" x="16" y="22" width="130" height="86" rx="6"/>
<path class="r w3" d="M30 42h50"/><path class="l" d="M30 58h100M30 70h86M30 82h94M30 94h60"/>
<text class="big" x="196" y="82">6,800+</text><text class="t" x="198" y="104">scripts, reused first</text>""",
    "recorder": """
<rect class="f l" x="12" y="14" width="196" height="122" rx="6"/><path class="l" d="M12 32h196"/><circle class="l" cx="24" cy="23" r="3"/><circle class="l" cx="34" cy="23" r="3"/><circle class="l" cx="44" cy="23" r="3"/>
<rect class="f r" x="150" y="40" width="48" height="18" rx="9"/><circle class="r" cx="161" cy="49" r="3.5"/><text class="tr" x="169" y="53">REC</text>
<path class="l" d="M26 70h90M26 86h120M26 102h70"/><rect class="r" x="100" y="96" width="60" height="14" rx="3"/><path class="k" d="M146 104l14 20 3-8 8-3z"/>
<path class="r w3" d="M224 30h18"/><path class="l" d="M250 30h52"/><path class="r w3" d="M224 60h18"/><path class="l" d="M250 60h40"/><path class="l w3" d="M224 90h18"/><path class="l" d="M250 90h48"/>""",
    "triage": "".join(
        f'<text class="t" x="14" y="{30 + k * 25}">{lbl}</text><rect class="{"fr r" if k == 0 else "f l"}" x="112" y="{20 + k * 25}" width="{w}" height="14" rx="3"/>'
        for k, (lbl, w) in enumerate([("Functional", 176), ("Config", 104), ("Permissions", 64), ("Integration", 64), ("Environment", 30)])),
    "data": """
<rect class="f l" x="14" y="14" width="292" height="122" rx="5"/><path class="l" d="M14 40h292M60 14v122M230 14v122"/>
<text class="tk" x="28" y="31">#</text><text class="tk" x="74" y="31">Test data row</text><text class="tk" x="244" y="31">Result</text>""" + "".join(
        f'<text class="t" x="30" y="{60 + k * 24}">{k + 1}</text><path class="l" d="M74 {56 + k * 24}h{w}"/>'
        + (f'<path class="r" d="M246 {56 + k * 24}l5 5 9-10"/>' if ok else f'<path class="k" d="M247 {51 + k * 24}l10 10M257 {51 + k * 24}l-10 10"/>')
        for k, (w, ok) in enumerate([(120, True), (96, True), (132, False), (104, True)])),
}


def viz(key):
    return f'<svg class="vz" viewBox="0 0 320 150" aria-hidden="true">{VIZ[key]}</svg>'


def cap_bento(items):
    """`items`: list of (span, icon, heading, desc, viz_key_or_None). `span`
    is 1 or 2 columns of a 4-column grid; each row's spans must total 4 (or
    the grid auto-flows, which still works, just less deliberately). A tile
    with a viz shows the drawn sketch; one without shows its line icon."""
    tiles = []
    for span, icon, h, d, vk in items:
        head = f'<div class="bento-viz">{viz(vk)}</div>' if vk else f'<div class="bento-ic">{LINE_ICONS[icon]}</div>'
        tiles.append(f'<div class="bento-tile bento-w{span}{" has-viz" if vk else ""}">{head}'
                     f'<div class="bento-body"><div class="bento-h">{h}</div><div class="bento-d">{d}</div></div></div>')
    return f'<div class="bento">{"".join(tiles)}</div>'


def split(title, body_html, sub=""):
    """Two-column editorial block for prose-only sections (heading left,
    copy right) -- replaces a heading stacked over two grey paragraphs,
    which is where most of the site's "dull format" pages lost the reader.
    The first paragraph renders as a lead (site.css `.split-body`)."""
    s = f"<p>{sub}</p>" if sub else ""
    return f'<div class="split"><div class="split-h"><h2>{title}</h2>{s}</div><div class="split-body">{body_html}</div></div>'


def stage_stepper(stages):
    """Implementation page's five stages as one interactive stepper instead
    of five full-height alternating rows (direct feedback, 2026-09-25: "the
    entire page spacing is a mess" -- five rows of a screenshot beside a
    short paragraph ran ~2,900px with most of it empty margin). A numbered
    rail on top, one stage's copy + screen below. nav.js's [data-stg]
    block switches stages (click, or arrow keys with roving tabindex);
    without JS a <noscript> style drops the rail and shows all five
    panels stacked, so every stage and its anchor id stays reachable. `stages`: list of dicts
    (id, icon, name, title, desc, stat, media, cap)."""
    steps, panels = [], []
    n = len(stages)
    for i, st in enumerate(stages):
        on = i == 0
        steps.append(f"""<button type="button" class="stg-step{' is-active' if on else ''}" id="stg-tab-{i}" aria-controls="{st['id']}" data-stg-step="{i}" role="tab" aria-selected="{'true' if on else 'false'}"{'' if on else ' tabindex="-1"'}>
        <span class="stg-node">{LINE_ICONS[st['icon']]}</span>
        <span class="stg-num">{i + 1:02d}</span>
        <span class="stg-name">{st['name']}</span>
      </button>""")
        stat = st.get("stat")
        stat_html = f'<div class="stg-stat"><b>{stat[0]}</b><span>{stat[1]}</span></div>' if stat else ""
        nxt = (f'<button type="button" class="stg-next" data-stg-go="{i + 1}">Next: {stages[i + 1]["name"]} {LINE_ICONS["arrow"]}</button>'
               if i + 1 < n else "")
        panels.append(f"""<div class="stg-panel{' is-active' if on else ''}" id="{st['id']}" data-stg-panel="{i}" role="tabpanel" aria-labelledby="stg-tab-{i}"{'' if on else ' hidden'}>
        <div class="stg-text">
          <div class="stg-kicker">Stage {i + 1:02d} of {n:02d}</div>
          <h3 class="stg-title">{st['title']}</h3>
          <p class="stg-desc">{st['desc']}</p>
          {stat_html}
          {nxt}
        </div>
        <figure class="stg-media">
          <div class="ph-frame"><div class="pt-browser-bar"><span></span><span></span><span></span></div><img src="{st['media']}" alt="{st['title']}" loading="lazy" /></div>
          {f'<figcaption class="ph-cap">{st["cap"]}</figcaption>' if st['cap'] else ""}
        </figure>
      </div>""")
    return f"""<div class="stg" data-stg>
  <div class="stg-rail" role="tablist" style="--n:{n}">
    <span class="stg-line"><span class="stg-line-fill"></span></span>
    {"".join(steps)}
  </div>
  <div class="stg-panels">{"".join(panels)}</div>
  <noscript><style>.stg-panel[hidden]{{display:grid}}.stg-panel+.stg-panel{{margin-top:20px}}.stg-rail{{display:none}}</style></noscript>
</div>"""


# ── Challenges section: stage timeline + one panel ──────────────────────────
# 2026-09-25: rebuilt from a supplied design export (lifecycle-section.html).
# Five clickable stages on a timeline above one panel that shows the chosen
# stage's four points; stages auto-advance with a progress line under each
# stage name (nav.js [data-ibl]). Copy is the export's own wording. One
# deliberate difference: the export draws the before-go-live half of the
# line and its nodes in charcoal; this site keeps the whole timeline red,
# per the earlier direct request. The "the real test" callout under the
# panel was removed on request (2026-09-25). Rendered server-side: without JS every stage's panel
# shows (noscript), so no content is hidden.
_ICO = lambda d: f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="{d}"/></svg>'
CHALLENGE_STAGES = [
    dict(name="Implement", headline="Designed right, built wrong",
         items=["What gets built drifts from what was agreed", "Data loads get rerun every time the numbers don&rsquo;t match", "Requirements, designs and test cases stop telling the same story", "Reports and integrations get checked too late to fix calmly"],
         icon="M12 2 2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"),
    dict(name="Testing", headline="Testing turns into the bottleneck",
         items=["Weeks go into writing test cases by hand", "SIT, E2E and UAT are all run by hand", "Business teams are pulled away from their day jobs for UAT", "No one can easily show which requirement a test proves"],
         icon="M9 3h6M10 3v6l-5 9a2 2 0 0 0 1.7 3h10.6a2 2 0 0 0 1.7-3l-5-9V3M7 15h10"),
    dict(name="Cutover", headline="Signed off on the date, not on readiness",
         items=["Opening balances still don&rsquo;t match on cutover weekend", "The mock cutover is never run end to end", "Access conflicts show up days before go live", "Go or no go comes down to gut feel, with no tested way back"],
         icon="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09zM12 15l-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2zM9 12H4s.55-3.03 2-4c1.62-1.08 5 0 5 0M12 15v5s3.03-.55 4-2c1.08-1.62 0-5 0-5"),
    dict(name="Run BAU", headline="Small changes, big ripple effects",
         items=["One rule change quietly touches dozens of processes", "Settings drift away from what was signed off", "Integrations break after a patch and no one notices", "Documentation is out of date a week after it&rsquo;s written"],
         icon="M22 12h-4l-3 9L9 3l-3 9H2"),
    dict(name="Evolve with Oracle", headline="Every quarterly update feels like a mini project",
         items=["Hundreds of changes each quarter, read through by hand", "You only learn what an update affects when something breaks", "Regression testing gets squeezed into two weeks", "New features get put off instead of used"],
         icon="M22 7l-8.5 8.5-5-5L2 17M16 7h6v6"),
]


def challenges_section():
    nodes, tabs, panels = [], [], []
    for i, st in enumerate(CHALLENGE_STAGES):
        on = i == 0
        cls = "ibl-node is-live" if i == 2 else "ibl-node"
        nodes.append(f'<button type="button" class="{cls}" data-ibl-go="{i}" aria-label="{st["name"]}" tabindex="-1">{_ICO(st["icon"])}</button>')
        tabs.append(f'<button type="button" class="ibl-tab" role="tab" id="ibl-tab-{i}" aria-controls="ibl-panel-{i}" aria-selected="{"true" if on else "false"}" tabindex="{0 if on else -1}" data-ibl-go="{i}"><span class="n">{st["name"]}</span><span class="h">{st["headline"]}</span><span class="track"><i></i></span></button>')
        items = "".join(f"<li>{t}</li>" for t in st["items"])
        panels.append(f'<div class="ibl-panel" id="ibl-panel-{i}" role="tabpanel" aria-labelledby="ibl-tab-{i}"{"" if on else " hidden"}><div><h3>{st["headline"]}</h3></div><ul class="ibl-list">{items}</ul></div>')
    return f"""<div class="ibl" data-ibl>
      <div class="ibl-head">
        <h2>Challenges most Oracle Fusion customers face</h2>
        <p>Risk doesn&rsquo;t stop at go live. It grows with every change and every release.</p>
      </div>
      <div class="ibl-body">
        <div class="ibl-scroll"><div class="ibl-track">
          <div class="ibl-row ibl-phases"><div class="b">Before go live</div><div class="g">Go live</div><div class="a">After go live</div></div>
          <div class="ibl-row ibl-nodes">{"".join(nodes)}</div>
          <div class="ibl-row ibl-tabs" role="tablist" aria-label="Stages">{"".join(tabs)}</div>
        </div></div>
        <div class="ibl-panels">{"".join(panels)}</div>
        <noscript><style>.ibl-panel[hidden]{{visibility:visible}}.ibl-panel{{grid-area:auto}}.ibl-panels{{gap:16px}}.ibl-tab .track{{display:none}}</style></noscript>
      </div>
    </div>"""


# ── Lifecycle section: platform arc + what it reads from and reports to ──
# 2026-09-25: rebuilt from a supplied design export (platform-section.html).
# The title and intro line above it are this site's own, kept on request;
# everything below is the export: one static SVG semicircle (five stages,
# the six AI verbs on the inner ring, the InfoBeans Oracle Assure mark in
# the middle) standing on a ground line, then two tile panels (the Oracle
# Fusion Cloud pillars it reads from, the team tools it reports to) and a
# "build on the same platform" bar. No JavaScript. The export's own section
# eyebrow and heading are dropped in favour of the kept title. Its #FCF3E1
# ground is swapped for this section's --white so the segment gaps and the
# centre disc blend into the page.
#
# The "Integrates with" list includes Azure DevOps/ServiceNow/Power BI/Teams,
# reachable through the REST API but without a dedicated built-in plugin
# (only Jira and Slack have one today). Kept per the earlier direct
# instruction that this list describes the platform's ecosystem, not only
# shipped connectors.
_LC_SVG = """<svg class="iba-arc" viewBox="115 75 970 485" role="img" aria-label="Lifecycle: Implement, Test, Release, Adopt, Assure, powered by QAVA from InfoBeans">
      <path class="iba-seg" d="M110.0,560.0 A490,490 0 0 1 203.6,272.0 L365.4,389.5 A290,290 0 0 0 310.0,560.0 Z" fill="#373742"><title>Implement</title></path>
      <path class="iba-seg" d="M203.6,272.0 A490,490 0 0 1 448.6,94.0 L510.4,284.2 A290,290 0 0 0 365.4,389.5 Z" fill="#5E2838"><title>Test</title></path>
      <path class="iba-seg" d="M448.6,94.0 A490,490 0 0 1 751.4,94.0 L689.6,284.2 A290,290 0 0 0 510.4,284.2 Z" fill="#8B2139"><title>Release</title></path>
      <path class="iba-seg" d="M751.4,94.0 A490,490 0 0 1 996.4,272.0 L834.6,389.5 A290,290 0 0 0 689.6,284.2 Z" fill="#BA1F3E"><title>Adopt</title></path>
      <path class="iba-seg" d="M996.4,272.0 A490,490 0 0 1 1090.0,560.0 L890.0,560.0 A290,290 0 0 0 834.6,389.5 Z" fill="#EA1B3C"><title>Assure</title></path>
      <path d="M318,560 A282,282 0 0 1 882,560 L805,560 A205,205 0 0 0 395,560 Z" fill="#EA1B3C"></path>
      <defs><path id="ibaVerbArc" d="M356.5,560 A243.5,243.5 0 0 1 843.5,560" fill="none"/></defs>
      <text class="iba-v"><textPath href="#ibaVerbArc" startOffset="8.33%" text-anchor="middle">Analyze</textPath></text>
      <text class="iba-v"><textPath href="#ibaVerbArc" startOffset="25.00%" text-anchor="middle">Generate</textPath></text>
      <text class="iba-v"><textPath href="#ibaVerbArc" startOffset="41.67%" text-anchor="middle">Recommend</textPath></text>
      <text class="iba-v"><textPath href="#ibaVerbArc" startOffset="58.33%" text-anchor="middle">Execute</textPath></text>
      <text class="iba-v"><textPath href="#ibaVerbArc" startOffset="75.00%" text-anchor="middle">Diagnose</textPath></text>
      <text class="iba-v"><textPath href="#ibaVerbArc" startOffset="91.67%" text-anchor="middle">Validate</textPath></text>
      <text x="231.0" y="406.6" class="iba-t">Implement</text>
      <text x="231.0" y="428.6" class="iba-i">FDD</text>
      <text x="231.0" y="446.6" class="iba-i">Configuration</text>
      <text x="231.0" y="464.6" class="iba-i">Process</text>
      <text x="231.0" y="482.6" class="iba-i">Readiness</text>
      <text x="371.9" y="203.6" class="iba-t">Test</text>
      <text x="371.9" y="225.6" class="iba-i">SIT</text>
      <text x="371.9" y="243.6" class="iba-i">E2E</text>
      <text x="371.9" y="261.6" class="iba-i">UAT</text>
      <text x="371.9" y="279.6" class="iba-i">Regression</text>
      <text x="371.9" y="297.6" class="iba-i">Automation</text>
      <text x="600.0" y="147.5" class="iba-t">Release</text>
      <text x="600.0" y="169.5" class="iba-i">Impact analysis</text>
      <text x="600.0" y="187.5" class="iba-i">Update validation</text>
      <text x="600.0" y="205.5" class="iba-i">Release readiness</text>
      <text x="828.1" y="221.6" class="iba-t">Adopt</text>
      <text x="828.1" y="243.6" class="iba-i">What’s new</text>
      <text x="828.1" y="261.6" class="iba-i">Feature discovery</text>
      <text x="828.1" y="279.6" class="iba-i">AI adoption</text>
      <text x="969.0" y="406.6" class="iba-t">Assure</text>
      <text x="969.0" y="428.6" class="iba-i">Continuous validation</text>
      <text x="969.0" y="446.6" class="iba-i">Monitoring</text>
      <text x="969.0" y="464.6" class="iba-i">RCA</text>
      <text x="969.0" y="482.6" class="iba-i">Evidence</text>
      <circle cx="600" cy="560" r="196" fill="var(--white)"></circle>
      <text x="600" y="452" class="iba-brand">InfoBeans</text>
      <text x="600" y="506" class="iba-name">QAVA AI</text>
    </svg>"""

_LC_BASE_T = """<div class="iba-base">
      <div class="iba-ground"></div>
      <div class="iba-cols">
        <div class="iba-col">
          <div class="iba-lbl"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#EA1B3C" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2 2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5"></path></svg>Works across your Oracle Fusion pillars</div>
          <div class="iba-grid">
            <div class="iba-tile iba-app"><b>ERP</b><span>Financials &amp; procurement</span></div>
            <div class="iba-tile iba-app"><b>HCM</b><span>People &amp; payroll</span></div>
            <div class="iba-tile iba-app"><b>SCM</b><span>Supply chain</span></div>
            <div class="iba-tile iba-app"><b>EPM</b><span>Planning &amp; close</span></div>
            <div class="iba-tile iba-app"><b>CX</b><span>Sales &amp; service</span></div>
            <div class="iba-tile iba-app"><b>OTM</b><span>Transportation</span></div>
          </div>
        </div>
        <div class="iba-col">
          <div class="iba-lbl"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#EA1B3C" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"></path></svg>Integrates with your team’s tools</div>
          <div class="iba-grid">
            <div class="iba-tile iba-tool"><b>Jira</b><span>Defects</span></div>
            <div class="iba-tile iba-tool"><b>Azure DevOps</b><span>Test plans</span></div>
            <div class="iba-tile iba-tool"><b>ServiceNow</b><span>Change</span></div>
            <div class="iba-tile iba-tool"><b>Power BI</b><span>Reporting</span></div>
            <div class="iba-tile iba-tool"><b>Slack</b><span>Alerts</span></div>
            <div class="iba-tile iba-tool"><b>Microsoft Teams</b><span>Sign off</span></div>
          </div>
        </div>
      </div>
      {_LC_MORE}
      <div class="iba-build">
        <p>Need something custom? Build on the same platform.</p>
        <div><code>REST APIs</code><code>MCP server</code><code>Webhooks</code></div>
      </div>
    </div>"""


# 2026-09-25, direct request: room for many more integrations. The six
# featured tiles stay; everything else sits in a native <details> panel
# below them, grouped by what the tool is for. No JavaScript. Edit the
# groups here.
INTEGRATION_GROUPS = [
    ("Test management", ["TestRail", "Zephyr", "Xray", "qTest", "OpenText ALM", "Azure Test Plans"]),
    ("Issues &amp; work tracking", ["Jira", "Jira Service Management", "Azure Boards", "GitHub Issues", "Asana"]),
    ("ITSM &amp; change", ["ServiceNow", "BMC Helix", "Freshservice", "Cherwell"]),
    ("CI/CD &amp; source", ["GitHub Actions", "GitLab CI", "Jenkins", "Azure Pipelines", "OCI DevOps", "Bitbucket"]),
    ("Reporting &amp; analytics", ["Power BI", "Tableau", "Oracle Analytics Cloud", "Looker", "Excel"]),
    ("Monitoring &amp; alerting", ["Splunk", "Datadog", "PagerDuty", "OCI Monitoring"]),
    ("Collaboration &amp; docs", ["Slack", "Microsoft Teams", "Confluence", "SharePoint", "Email"]),
    ("Identity &amp; access", ["Microsoft Entra ID", "Okta", "OCI IAM", "SAML 2.0 SSO"]),
]
_INT_COUNT = sum(len(t) for _, t in INTEGRATION_GROUPS)
_LC_MORE = f"""<details class="iba-more">
        <summary><span>See all {_INT_COUNT} integrations</span><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>
        <div class="iba-more-grid">{"".join(
            f'<div class="iba-more-group"><div class="iba-more-h">{name}</div><div class="iba-more-chips">{"".join(f"<span>{t}</span>" for t in tools)}</div></div>'
            for name, tools in INTEGRATION_GROUPS)}</div>
        <p class="iba-more-foot">Not listed? Anything with a REST API or webhook can be connected.</p>
      </details>"""
_LC_BASE = _LC_BASE_T.replace("{_LC_MORE}", _LC_MORE)


def lifecycle_diagram():
    return f"""<section class="lc-section" id="lifecycle">
  <div class="lc-inner">
    <h2 class="lc-title">A team of AI agents, one for every stage</h2>
    <p class="lc-sub">Implement, test, release, adopt and assure. Each stage has its own agents, they share one Oracle Fusion context and pass work to each other, and your team signs off at every step.</p>
    <div class="iba">
      {_LC_SVG}
      {_LC_BASE}
    </div>
  </div>
</section>"""


# ── "The product": solutions switcher ──────────────────────────────────────
# 2026-09-25: rebuilt from a supplied design export (solutions-section.html +
# four embedded animations in assets/videos/), second revision: the whole
# switcher sits in one card, a full-width 4-column pill tab bar with a
# progress line under the active tab, one stage that crossfades between the
# four looping animations (all the same 1740x840 canvas now, so none is
# narrowed), and one info row below (headline, body, stat, CTA).
# Each tab advances to the next when its animation has run for `dur`
# seconds. Everything pauses while the section is off screen. Behaviour
# lives in assets/nav.js ([data-ibs]).
#
# Differences from the export, on purpose:
#   - Stats: the export's 30% / 70% / 3 days / 1.5 days are replaced with the
#     figures used everywhere else on the site (80% testing effort, 70%
#     release validation, 85% FDD turnaround), so this section doesn't
#     contradict the stats panel directly below it or the methodology page.
#     Implementation carries 30% faster implementation cycles (direct
#     request, 2026-09-25): conservative against case study 1's own
#     8 -> 5 months requirements to go live (37.5%).
#   - A one-line honesty caption per solution, as every product visual on
#     this site carries one.
#   - Markup is rendered server-side (tabs, frames and all four info blocks),
#     so it reads correctly without JavaScript.
PRODUCT_SOLUTIONS = [
    dict(tab="Implementation Assurance",
         headline="Agents that know what changed, where, and what it could break",
         body="When a requirement or a configuration workbook changes, agents trace it through the FDD, the setup and the tests that depend on it, and flag what is likely to fail before SIT finds it. Your leads decide what happens next.",
         agents=("Requirements agent", "Configuration review agent", "Estimation agent"),
         stat=("30%", "faster implementation cycles"),
         video="assets/videos/implementation-assurance.html", dur=20,
         cap="",
         href="implementation/"),
    dict(tab="Fusion Testing",
         headline="Agentic test automation, SIT to hypercare",
         body="Reusable scripts from the library, overnight end to end runs, and a proposed fix whenever a screen changes. Nothing is changed until someone on your team approves it.",
         agents=("Test design agent", "Execution agent", "Triage agent"),
         stat=("80%", "less testing effort"),
         video="assets/videos/fusion-testing.html", dur=26,
         cap="",
         href="fusion-testing/"),
    dict(tab="Quarterly Release Validation",
         headline="Every quarterly update, ready before Production",
         body="Generative AI reads Oracle's readiness document and separates mandatory from opt in changes. Risk is ranked against the modules you run, and a regression suite is built for your team to approve.",
         agents=("Release reading agent", "Impact agent", "Regression planning agent"),
         stat=("70%", "faster release validation"),
         video="assets/videos/release-validation.html", dur=20,
         cap="",
         href="release-validation/"),
    dict(tab="FDD Generation",
         headline="From workshop notes to a traced FDD",
         body="Upload transcripts, requirement sheets and notes. A first draft of every section lands on your template, each line linked to where it came from, ready for your SME to review.",
         agents=("Drafting agent", "Source check agent"),
         stat=("85%", "faster FDD turnaround"),
         video="assets/videos/fdd-generation.html", dur=20,
         cap="",
         href="fdd-generation/"),
]


def product_tabs(depth, rel, ver):
    """`rel`: build_site.py's rel(depth). `ver`: build_site.py's CSS_VERSION,
    cache-busting the animation iframe srcs the same way site.css/JS are."""
    r = rel(depth)
    arrow = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>'
    tabs, frames, infos = [], [], []
    for i, s in enumerate(PRODUCT_SOLUTIONS):
        on = i == 0
        tabs.append(
            f'<button type="button" class="ibs-tab" role="tab" id="ibs-tab-{i}" aria-controls="ibs-info-{i}" '
            f'aria-selected="{"true" if on else "false"}" tabindex="{0 if on else -1}" data-dur="{s["dur"]}">'
            f'{s["tab"]}<span class="ibs-prog" aria-hidden="true"><i></i></span></button>')
        frames.append(
            # No loading="lazy" here: all four frames are stacked (absolutely
            # positioned, opacity-toggled) in the same .ibs-stage container, not
            # placed further down the page — the browser's lazy-load viewport
            # heuristic never fires for the non-active ones, so a visitor who
            # switches tabs got a permanently blank iframe. Four self-contained
            # bundles (~1-1.7MB each) load fine eagerly; this isn't an infinite
            # scroll of media.
            f'<iframe class="ibs-frame{" is-active" if on else ""}" '
            f'src="{r}{s["video"]}?v={ver}" title="{s["tab"]} animation" tabindex="-1" aria-hidden="true" '
            f'scrolling="no"></iframe>')
        agents_html = "".join(f'<span class="ibs-agent">{a}</span>' for a in s["agents"])
        infos.append(f"""<div class="ibs-info" id="ibs-info-{i}" role="tabpanel" aria-labelledby="ibs-tab-{i}"{"" if on else " hidden"}>
        <h3>{s["headline"]}</h3>
        <p>{s["body"]}</p>
        <div class="ibs-stat"><b>{s["stat"][0]}</b><span>{s["stat"][1]}</span></div>
        <div class="ibs-cta"><a href="{r}{s["href"]}" aria-label="Explore {s["tab"]}">Explore{arrow}</a></div>
        <div class="ibs-agents"><span class="ibs-agents-h">{LINE_ICONS["sparkle"]}Agents on this</span>{agents_html}</div>
        {f'<p class="ibs-cap">{s["cap"]}</p>' if s["cap"] else ""}
      </div>""")
    return f"""<div class="ibs" data-ibs>
      <div class="ibs-tabs" role="tablist" aria-label="QAVA solutions">{"".join(tabs)}</div>
      <div class="ibs-stage">{"".join(frames)}</div>
      <div class="ibs-infos" aria-live="polite">{"".join(infos)}</div>
      <noscript><style>.ibs-info{{grid-area:auto}}.ibs-info[hidden]{{visibility:visible}}.ibs-info+.ibs-info{{margin-top:32px}}.ibs-prog{{display:none}}</style></noscript>
    </div>"""


def build_all(g):
    global LINE_ICONS
    LINE_ICONS = g["LINE_ICONS"]
    build, page_head, zone, cta = g["build"], g["page_head"], g["zone"], g["cta"]
    proof, security_teaser, icp = g["proof"], g["security_teaser"], g["icp"]
    testimonials = g["testimonials"]
    comparison, security_ledger = g["comparison"], g["security_ledger"]
    security_governance = g["security_governance"]
    security_certifications = g["security_certifications"]
    nav_groups, nav_singles = g["NAV_GROUPS"], g["NAV_SINGLES"]
    rel = g["rel"]
    written = []

    # ══════════════════════════════════════════════════════════ HUB ══════════
    # 2026-09-19: "Option C" promoted from static/marketing/oracle-ai-site/
    # variant-c/ into the real hub, per the review decision to sequence the
    # story as requirements -> go live -> every release after, instead of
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
    # (Requirements/Build & CRP/Data Migration/SIT/UAT/Go Live, modeled on a
    # client's own phase table) instead of the original 4-stage one -- see
    # product_tabs()'s own call to implementation_dashboard().

    # Category comparison, not a named-competitor one: this site's own rule
    # (see the module docstring) is that no competitor is named, so the two
    # left columns are categories a technical evaluator would already
    # recognize -- record and playback tools and test management platforms --
    # rather than Opkey/ATP/Provar/Functionize by name. Every InfoBeans row is
    # a capability already claimed elsewhere on this site (taxonomy-driven
    # coverage, script library size, failure classification), not a new,
    # unverifiable claim invented for this table.
    # 2026-09-22, direct correction: an all-X sweep against both categories
    # read as a false claim, not confidence -- record and playback tools do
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
    # 2026-09-23, direct request: dropped the self healing/locator-repair row
    # outright rather than reworded -- it's a capability record and playback
    # tools also commonly claim, so the row wasn't a clean differentiator to
    # begin with. Not relocated elsewhere on this table.
    # 2026-09-25, direct request ("too many line items"): the nine
    # single-claim rows are grouped into five, each a short title plus one
    # plain line. Marks keep the same honesty rule as before: a merged row
    # takes the kindest mark either of its old rows earned for a category.
    COMPET_ROWS = [
        ("Knows what to test",
         "Coverage comes from your Oracle process taxonomy, and every quarterly release is mapped to your modules.",
         "partial", "partial", True),
        ("Builds the tests for you",
         "Matching scripts come from a 6,800+ script library first. Only the gaps are generated.",
         "partial", False, True),
        ("Runs and triages on its own",
         "Runs overnight unattended, and every failure is classified by root cause before anyone opens a log.",
         "partial", "partial", True),
        ("Writes the design document",
         "A structured FDD is drafted from your requirements, not just linked to them.",
         False, False, True),
        ("No licence to keep paying",
         "You own the test assets. No per seat fee, and execution scales with your scope.",
         False, False, True),
    ]
    def _mark(v):
        if v is True:
            return '<span class="compet-check" aria-label="Yes">&#10003;</span>'
        if v == "partial":
            return '<span class="compet-partial">Partial</span>'
        return '<span class="compet-x" aria-label="No">&#10005;</span>'
    compet_rows_html = "".join(
        f'<tr><th scope="row"><b>{title}</b><span>{sub}</span></th><td data-label="Record and playback">{_mark(a)}</td><td data-label="Test management">{_mark(b)}</td><td class="compet-us" data-label="QAVA">{_mark(c)}</td></tr>'
        for title, sub, a, b, c in COMPET_ROWS
    )
    competitive_positioning = f"""<div class="compet-grid">
  <table class="compet-table">
    <thead><tr><th></th><th>Record and playback tools<small>Replay the clicks you record</small></th><th>Test management platforms<small>Plan and track the tests you write</small></th><th class="compet-us">{g["PRODUCT"]}<small>Decides, builds, runs and triages</small></th></tr></thead>
    <tbody>{compet_rows_html}</tbody>
  </table>
</div>
"""

    # Hero CTA -- 2026-09-23, promoted from variant-e per direct feedback:
    # the eyebrow line is gone outright, and the two-button CTA (book a call
    # / scroll to product) is replaced by a lead-capture row (email + "Talk
    # to an expert"), plus a lighter secondary link straight to the new
    # lifecycle diagram. 2026-11-25: now backed by a real endpoint
    # (POST /api/marketing/leads, assets/lead-form.js) instead of a mailto:
    # link -- the mailto: form only opened a draft email in whatever mail
    # client the visitor's OS had configured (often nothing, on a work
    # laptop), so most submissions silently went nowhere. `hp` is a
    # honeypot field, hidden by CSS, never filled by a real visitor.
    hub = f"""<section class="hero-section hero-min">
  <div class="hero-min-inner">
    <h1 class="hero-title hero-title-fit">From requirements to go&nbsp;live&nbsp;to <strong>every release after it</strong></h1>
    <p class="hub-sub">AI agents work across your Oracle Fusion program: requirements, FDDs, configuration and testing through go live, then every quarterly release after it, without starting over each time.</p>
    <form class="lead-form">
      <div class="lead-field">
        <svg class="lead-field-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg>
        <input type="email" name="email" class="lead-input" placeholder="Work email" required
               pattern="[^\s@]+@[^\s@]+\.[^\s@]+" title="Enter a full email address, including the domain (e.g. name@company.com)" />
      </div>
      <input type="text" name="hp" class="lead-hp" tabindex="-1" autocomplete="off" aria-hidden="true" />
      <button type="submit" class="btn btn-red lead-submit">Talk to an expert</button>
    </form>
    <a href="#lifecycle" class="lead-secondary">See QAVA in action &darr;</a>
  </div>
</section>

<section class="offer-zone hub-challenge" style="background:var(--gray-bg)">
  <div class="section-inner">
    {challenges_section()}
    <p class="prose" style="margin-top:18px"><a href="release-advisory-26d/" class="inline-link">Read our 26D Release Advisory &rarr;</a></p>
  </div>
</section>

{lifecycle_diagram()}

<section class="offer-zone hub-product" id="product">
  <div class="section-inner">
    <div class="zone-head"><span class="ai-chip">{LINE_ICONS["sparkle"]}Agentic AI</span><h2>One platform, connected end to end</h2><p>Generative AI and agents across implementation, testing, quarterly releases and FDDs, each shown in a short walkthrough.</p></div>
    {product_tabs(0, g["rel"], g["CSS_VERSION"])}
  </div>
</section>

<!-- 2026-09-24: proof()/"In practice" and security_teaser()/"Before your
     security team asks" both removed from the hub specifically, per direct
     feedback -- both still run on every other page (Approach and Security
     carry security_teaser; Approach carries proof too), just no longer
     repeated here on top of everything else the hub already covers. -->

<!-- Hub stats: a contained red panel with four outcomes. -->
<section class="stats-strip">
  <div class="stats-panel">
    <div class="ss-item"><div class="ss-num">80%</div><div class="ss-label">less testing effort across an Oracle Fusion implementation</div></div>
    <div class="ss-item"><div class="ss-num">70%</div><div class="ss-label">faster validation of each quarterly Oracle release</div></div>
    <div class="ss-item"><div class="ss-num">85%</div><div class="ss-label">faster FDD creation, start to finish</div></div>
    <div class="ss-item"><div class="ss-num">6,800+</div><div class="ss-label">prebuilt, reusable test scripts in the library</div></div>
  </div>
</section>

{testimonials(0, exclude_tag="security")}

{cta("Bring us the Oracle Fusion challenge in front of you",
     "A release to validate, a go live to prepare for, or requirements waiting to become an FDD: whatever it is, we'll show you exactly what we'd do with it on a call, inside a week.",
     "Book a working session", 0)}
"""
    g["EXTRA_SCRIPTS"][""] = ["assets/lead-form.js"]
    written.append(build("", "Oracle Fusion Assurance, End to End | InfoBeans QAVA",
                         "One platform for the whole Oracle Fusion program: requirements, FDD generation, configuration review, testing and quarterly release validation, built by InfoBeans.",
                         hub, depth=0, active=""))

    # ═══════════════════════════════════════════════════ IMPLEMENTATION ══════
    # The umbrella page requested explicitly (2026-09-21): "Implementation
    # Testing" and "FDD Generation" each cover one stage well, but nothing
    # showed the platform across the *whole* implementation as one connected
    # set of capabilities the way a prospect comparing full-lifecycle tools
    # expects. Structured as a stage sequence (discovery/requirements,
    # configuration, testing, estimation, go live) rather than a feature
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
    # 2026-09-25: the five alternating feature_row()s became one
    # stage_stepper() (see its docstring) -- same five stages, same copy,
    # same screens and captions, just one at a time instead of stacked.
    impl_stages = [
        dict(id="requirements", icon="doc", name="Requirements &amp; Design",
             title="Requirements in, a structured FDD out",
             desc="Every section of the generated FDD traces back to the requirement that produced it, on your own document templates. Your SME reviews it line by line instead of drafting from a blank page.",
             stat=("85%", "faster FDD turnaround"),
             media="../assets/variant-fdd-view.png",
             cap=""),
        dict(id="config-review", icon="sliders", name="Configuration Review",
             title="Configuration review, not just test review",
             desc="An agent reviews your Fusion configuration workbook against known good patterns and flags gaps before that configuration ever reaches a test script. It is not connected to a live DEV, TEST or PROD tenant. It reviews and diffs the workbooks you give it, one version against the next.",
             stat=None,
             media="../assets/variant-config-review-view.png",
             cap=""),
        dict(id="test-automate", icon="play", name="Test &amp; Automate",
             title="Coverage planned, scripts pulled from the library first",
             desc="Coverage is planned against your configured modules from the same taxonomy the FDD used. Matching scripts come from the automation library before anything is generated, and the suite runs unattended overnight.",
             stat=("80%", "overall testing effort reduction"),
             media="../assets/product-implementation-view.png",
             cap=""),
        dict(id="estimation", icon="chart", name="Estimate &amp; Plan",
             title="Effort sized before you commit the team",
             desc="Effort for a testing or configuration push is estimated from the same Oracle process taxonomy the rest of the platform uses, combined with delivery constants tuned from real engagements. A planning input for your steering committee, not a contractual commitment.",
             stat=None,
             media="../assets/variant-estimate-view.png",
             cap=""),
        dict(id="go-live", icon="cycle", name="Go Live &amp; Every Release",
             title="Hypercare, then every quarterly release after it",
             desc="Automated checks keep running against the live system through hypercare, not just at go live. Every quarterly release after that gets read and mapped to the modules you actually run before anyone opens a ticket.",
             stat=("70%", "faster release validation"),
             media="../assets/product-release-validation-view.png",
             cap=""),
    ]

    body = page_head(
        "Implementation Assurance",
        "One platform across the whole implementation, <em>not just the tests</em>",
        "Requirements, configuration, testing and estimation usually live in separate tools and separate spreadsheets that never talk to each other. Here they read from the same Oracle taxonomy and hand off to each other automatically.",
        "",
        actions=[("Book a working session", "contact/"), ("Walk the five stages", "#stages")],
        media=("assets/product-program-dashboard.png", "")) + f"""
<section class="offer-zone" id="stages">
  <div class="section-inner">
    {zone("", "Five stages, one platform", "Each stage hands its output to the next. Pick a stage to see what the platform does there.")}
    {stage_stepper(impl_stages)}
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("", "Everything the platform does across an implementation", "Nine named capabilities, for checking off against whatever else you are evaluating.")}
    {cap_bento([
        (2, "doc", "FDD generation", "Requirements in, a structured first draft out, every section traceable to the requirement it came from.", "fdd"),
        (1, "sliders", "Config workbook review", "Gaps and risks flagged against known good patterns before they reach testing.", None),
        (1, "diff", "Config diffing", "One workbook version compared against the next, so a change is visible before it fails a test.", None),
        (1, "wand", "Test case generation", "Coverage planned against your configured modules, library scripts pulled first.", None),
        (1, "heal", "Self healing execution", "A broken locator is rediscovered and the repair held for review before a later run trusts it.", None),
        (2, "chart", "Effort estimation", "A testing or configuration push sized from real delivery constants before a team is committed to it.", "estimate"),
        (2, "radar", "Release impact analysis", "Every quarterly release read and mapped to the modules you actually run.", "impact"),
        (1, "funnel", "Regression suite building", "Predicted at risk tests resolved into a reviewable suite a human approves before it runs.", None),
        (1, "link", "Full traceability", "Every executed step, test case and FDD section links back to its requirement.", None),
    ])}
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Bring us one stage, or all of them",
     "Send a requirement, a config workbook, or a release document. We will show you what the platform does with it, on a call, inside a week.",
     "Book a working session", 1)}
"""
    written.append(build("implementation",
                         "Implementation | InfoBeans QAVA",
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
          <label class="calc-label" for="tc-modules">How many modules total?</label>
          <input class="calc-input" type="number" id="tc-modules" value="12" min="0" />
          <div class="calc-help">Scales the computed script count against each selected pillar's real module total, so more modules mean proportionally more scripts.</div>
        </div>
        <div class="calc-field">
          <label class="calc-label" for="tc-integrations">Number of integrations</label>
          <input class="calc-input" type="number" id="tc-integrations" value="3" min="0" />
          <div class="calc-help">Real Oracle Integration Cloud flow count. It feeds the engine's own integration scenario scripts, not a separate estimate.</div>
        </div>
      </div>
      <div class="calc-field">
        <label class="calc-label" for="tc-coverage">Coverage depth</label>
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
    {zone("Inputs", "Two quick questions", "Tell us your Oracle scope and we'll show you where InfoBeans can cut effort. No long form to fill in.")}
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
          <label class="calc-label" for="roi-modules">How many modules total?</label>
          <input class="calc-input" type="number" id="roi-modules" value="12" min="0" />
        </div>
        <div class="calc-field">
          <label class="calc-label" for="roi-coverage">Coverage depth</label>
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
            <label class="calc-label" for="roi-personalizations">Number of personalizations / customizations</label>
            <input class="calc-input" type="number" id="roi-personalizations" value="10" min="0" />
            <div class="calc-help">Above 20, the Personalizations activity band scales up. It's a seeded planning band, not a formula per item.</div>
          </div>
          <div class="calc-field">
            <label class="calc-label" for="roi-integrations">Number of integrations</label>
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
                         "ROI Analysis | InfoBeans QAVA",
                         "Estimate Oracle Fusion testing effort, or effort and cost across the whole implementation lifecycle, live and computed from your real scope.",
                         body))

    # ═══════════════════════════════════════════ IMPLEMENTATION TESTING ══════
    # The full seven-stage rail, restored from the single-page variant. The
    # earlier four-card version dropped Initiation, Business Sign off and
    # Go Live, which is most of the story: the rail is meant to show the chain
    # running from the moment testing starts through to hypercare.
    rail = [
        ("trigger", "Initiation", "Implementation reaches the testing phase and the pipeline takes over."),
        ("", "Coverage &amp; library", "Decides what already exists, pulls matching scripts from our prebuilt Oracle test library, and generates only the rest."),
        ("", "Unattended execution", "Runs the full suite overnight without a person watching it, adjusting as it goes."),
        ("", "Failure triage", "Root cause analysis on every failure, classified as a functional issue, a config issue, a permissions problem, an integration failure or an environment issue."),
        ("", "Closure regression", "Reruns the affected scripts after fixes and confirms closure, with no manual retrigger."),
        ("", "Business sign off", "Stakeholders review the results and approve."),
        ("result", "Go live", "A smooth go live, then hypercare with automated daily checks running against your system."),
    ]
    rail_html = "".join(
        f'<div class="rail-step {cls}"><div class="rail-card"><span class="k">{k}</span><span class="d">{d}</span></div></div>'
        for cls, k, d in rail
    )
    extras = [
        ("Cross pillar coverage, including integrations, extensions and reports",
         "ERP, SCM, HCM and Transportation Management are usually tested in silos, so cross pillar flows, custom integrations, extensions and reports get missed. Coverage is planned across all of it together, in one pass."),
        ("From the library first",
         "Most projects script every test from zero. Our Oracle automation library is checked before anything is generated, which turns weeks of scripting into hours."),
        ("Unattended, self healing execution",
         "Runs end to end overnight, from FDD to go live. A broken locator is rediscovered and the repair proposed rather than stopping the run."),
        ("Risk based, with a human gate",
         "High impact flows are triaged first, but an SME still approves scope before generation and results before sign off."),
        ("Full traceability",
         "Every executed step and test case is linked back to its FDD requirement."),
    ]
    extras_html = "".join(
        f'<div class="rail-extra-row"><span class="dot"></span><span><strong>{h}:</strong> {d}</span></div>'
        for h, d in extras
    )
    body = page_head(
        "Fusion Testing",
        "Testing that keeps up with your go live date",
        "SIT, E2E and UAT across ERP, SCM, HCM and Transportation Management is still scripted and run by hand, one pillar at a time. This takes that over and runs it as one pipeline.",
        ICP,
        actions=[("Set up a pilot run", "contact/"), ("See the pipeline", "#pipeline")],
        media=("assets/product-test-execution-view.png", "")) + f"""
<section class="offer-zone" id="pipeline">
  <div class="section-inner">
    <div class="rail-layout">
      <div class="rail-left">
        <h2>From the testing phase through to <strong>hypercare</strong></h2>
        <div class="rail-stat" style="margin-bottom:24px;">
          <div class="num">80%</div>
          <div class="label">overall testing effort reduction</div>
        </div>
        {library_proof_strip()}
        <p style="margin-bottom:16px;">Seven stages run without a person kicking off each one. A human enters at sign off by design, not because the run stalled.</p>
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
    </div>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("", "What is in the platform", "Named capabilities rather than adjectives, so you can check them off against whatever else you are evaluating.")}
    {cap_bento([
        (2, "library", "Prebuilt Oracle test library", "Proven scripts across ERP, SCM, HCM and Transportation Management, reused before anything is generated.", "library"),
        (1, "search", "Test discovery", "Coverage planned against your configured modules and process taxonomy, not a generic checklist.", None),
        (1, "heal", "Self healing execution", "A broken locator is rediscovered and the repair proposed, then held for human review before a later run trusts it.", None),
        (2, "triage", "Failure triage", "Every failure classified as functional, configuration, permissions, integration or environment, so the report arrives already sorted.", "triage"),
        (2, "camera", "Evidence and traceability", "Screenshots, timings and per step results on every run, linked back to the originating requirement.", None),
        (2, "flow", "Full scope coverage", "Integrations, extensions, custom reports and multistep processes like procure to pay tested alongside core flows.", None),
        (2, "table", "Data driven runs", "One approved flow executed across a table of test data, each row passing or failing on its own.", "data"),
    ])}
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Point it at one pillar and see",
     "Pick the pillar you trust least right now. We will generate and run coverage against it and walk you through what came back.",
     "Set up a pilot run", 1,
     secondary=("Read two similar engagements", "case-studies/"))}
"""
    written.append(build("fusion-testing",
                         "Fusion Testing | InfoBeans QAVA",
                         "Unattended Oracle Fusion SIT, E2E and UAT testing across ERP, SCM, HCM and Transportation Management.",
                         body))

    # ═══════════════════════════════════════════════ RELEASE VALIDATION ══════
    body = page_head(
        "Quarterly Release Validation",
        "A standing process, running every quarter, on its own",
        "Oracle's release cadence is a cycle, not a one off event. What handles it should be a standing process, not a checklist somebody dusts off four times a year.",
        ICP,
        actions=[("Send us a release document", "contact/"), ("See the quarterly cycle", "#cycle")],
        media=("assets/product-release-impact-heatmap.png", "")) + f"""
<section class="offer-zone" id="cycle">
  <div class="section-inner">
    <div class="cycle-wrap">
      <div class="cycle-side">
        <h2 style="font-size:clamp(24px, 3vw, 34px); font-weight:600; letter-spacing:-.02em; line-height:1.18; margin:10px 0 14px;">Four stages around <strong style="color:var(--red)">every update</strong></h2>
        <p style="font-size:14.5px; font-weight:300; color:var(--text-2); line-height:1.7; margin-bottom:24px;">They plan, execute and adapt around each release without a human kicking off the run. Release verified is what the four produce together, not a fifth stage.</p>
        <div class="rail-stat">
          <div class="num">70%</div>
          <div class="label">faster release validation</div>
        </div>
      </div>
      <div class="orbit">
        <div class="orbit-ring"></div>
        <div class="orbit-hub">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/></svg>
          <span class="t">Oracle quarterly release</span>
        </div>
        <div class="orbit-node n1"><span class="k">Release analysis</span><span class="d">Reads the readiness document and maps each change to your configured modules</span></div>
        <div class="orbit-node n2"><span class="k">Regression run</span><span class="d">Plans and runs regression against the affected areas unattended</span></div>
        <div class="orbit-node n3"><span class="k">Risk ranking</span><span class="d">Works through the impact and ranks it by risk to your estate</span></div>
        <div class="orbit-node n4"><span class="k">Evidence pack</span><span class="d">Assembles the certified, ready to review report with evidence attached</span></div>
      </div>
    </div>
    <div class="result-banner">Release verified, with the evidence trail attached and a human reviewing before sign off.</div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {split("Why it does not invent a feature that is not in the release", '''<p class="prose">Release analysis is only useful if it is anchored to the actual document. The platform extracts a structured feature catalogue from the Oracle readiness document at ingestion time, and effort, enablement steps and benefits stay empty unless that document stated them. Nothing is filled in from a model's general knowledge of Oracle.</p>
    <p class="prose">Findings are then checked against your configured module list, so a change to something you do not run does not arrive as an action item. Severity is calibrated by a rules pass, because models inflate severity and a report where everything is critical gets ignored.</p>''')}
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("", "What runs each quarter", "The same named capabilities you would compare against any other Oracle release tool.")}
    {cap_bento([
        (2, "radar", "Release impact analysis", "Each Oracle change mapped against your configured module list, so changes to things you do not run never reach your backlog.", "impact"),
        (1, "sparkle", "Change intelligence", "Opt in versus mandatory changes separated, with the enablement steps Oracle actually documented.", None),
        (1, "scale", "Severity calibration", "A rules pass corrects inflated severity, because a report where everything is critical gets ignored.", None),
        (2, "funnel", "Regression suite building", "Predicted at risk tests resolved into a real, reviewable suite that a human approves before it runs.", "suite"),
        (1, "layout", "Redwood readiness", "Redwood UI changes surfaced separately, since they break navigation rather than logic.", None),
        (1, "catalog", "What's New catalogue", "A per release feature catalogue extracted from the Oracle document, never filled in from general knowledge.", None),
    ])}
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("The product", "What a release validation pass looks like", "New capabilities, enhancements and retirements mapped to your modules, with the effort broken out by area.")}
    <div class="shot">
      <img src="../assets/product-release-validation-view.png" alt="Release impact analysis screen showing new, enhanced and retiring changes broken down by module, with module coverage and where the testing effort falls" loading="lazy" />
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
                         "Quarterly Release Validation | InfoBeans QAVA",
                         "Reads each Oracle Fusion release, maps impact to your configured modules and runs the regression unattended.",
                         body))

    # ══════════════════════════════════════════════════ FDD GENERATION ═══════
    body = page_head(
        "FDD Generation",
        "The same FDD, a review cycle instead of a drafting cycle",
        "A design document either starts as a blank page and gets filled in by hand, or it starts as a structured first draft that already cites the requirements it came from.",
        ICP,
        actions=[("Compare against your own FDD", "contact/"), ("See both ways", "#both-ways")],
        media=("assets/variant-fdd-view.png", "")) + f"""
<section class="offer-zone" id="both-ways">
  <div class="section-inner">
    {zone("", "The same document, produced two ways")}
    <!-- The hub card promises 85% here, so the page has to carry that figure
         and show the arithmetic behind it. -->
    <div class="rail-stat" style="margin-bottom:22px;max-width:420px">
      <div class="num">85%</div>
      <div class="label">faster FDD creation</div>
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
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("", "What is in the generator", "The same view of named capabilities as the other offerings, so the pages compare like for like.")}
    {cap_bento([
        (2, "link", "Requirement traceability", "Every section of the document links back to the requirement that produced it, so coverage gaps are visible rather than discovered at review.", "fdd"),
        (2, "doc", "Your own templates", "Output follows your existing FDD structure rather than imposing ours. Word, Excel and PDF.", None),
        (2, "catalog", "Verified role and report catalogue", "Role and report references resolve against a verified catalogue, so the document never cites an Oracle report that does not exist.", None),
        (2, "flag", "Gap flagging", "Anything the requirements did not answer is marked for an SME instead of being filled in plausibly.", "config"),
    ])}
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {split("The SME reviews, rather than redrafts", '''<p class="prose">The difference is not that a document appears faster. It is where your SME enters the process. Reviewing a structured draft that already cites its requirements is a different job from writing one from a blank page, and it is the job SMEs are actually scarce for.</p>
    <p class="prose">Output formats are Word, Excel and PDF, on your own templates. Role and report references are resolved against a verified catalogue rather than generated, so the document does not cite an Oracle report that does not exist.</p>''')}
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Give it a requirement set you have already written",
     "The fastest way to judge this is against an FDD your team produced by hand. Send one requirement set and compare the draft to what you wrote.",
     "Compare against your own FDD", 1)}
"""
    written.append(build("fdd-generation",
                         "FDD Generation | InfoBeans QAVA",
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
    <p style="margin-top:14px"><a href="../comparison/" class="inline-link">See the category by category comparison &rarr;</a></p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {split("Yes, there are agents in here", '''<p class="prose">We have deliberately stopped leading with that word, because "AI powered" tells an Oracle architect nothing about whether the output can be trusted. So, plainly: agents do the reading and the drafting. They read release documents and requirements, and they draft test cases and FDD sections, running on InfoBeans' own intelligence engine -- tuned specifically for Oracle ERP work, with custom flows built for Oracle Fusion and tailored further by industry.</p>
    <p class="prose">What they do <em>not</em> do is decide what counts as verified. Scope resolution, severity calibration, failure classification and execution are deterministic code working against governed reference data. An agent proposes; the rules and the reference data constrain; a person signs off. That split is the whole design, and it is the reason the rest of this page can make specific promises instead of adjectives.</p>''')}
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("Control", "The four places a human signs off")}
    <div class="steps-grid">
      <div class="step-card"><div class="step-ic">{LINE_ICONS["user-check"]}</div><div class="step-title">Before generation</div><div class="step-desc">An SME approves the scope the platform is about to work from.</div></div>
      <div class="step-card"><div class="step-ic">{LINE_ICONS["gate"]}</div><div class="step-title">Before a sensitive action</div><div class="step-desc">Anything classified as submit, approve or delete requires explicit confirmation before it executes.</div></div>
      <div class="step-card"><div class="step-ic">{LINE_ICONS["shield"]}</div><div class="step-title">Before sign off</div><div class="step-desc">A person reviews results before they count toward release sign off.</div></div>
      <div class="step-card"><div class="step-ic">{LINE_ICONS["heal"]}</div><div class="step-title">Before a repair is trusted</div><div class="step-desc">A locator the self healing engine repaired is held for review. A test cannot quietly return to a passing state.</div></div>
    </div>
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Ask us the hard version of these questions",
     "Bring your architect and your QA lead. We will go through the grounding rules, the sign off gates and the failure modes in detail.",
     "Book a technical session", 1)}
"""
    written.append(build("approach", "Our Approach | InfoBeans QAVA",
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
        "Record and playback tools and test management platforms solve a different problem. We don't name vendors; this compares the categories, on five things that matter.",
        ICP) + f"""
<section class="offer-zone compet-zone">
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
    written.append(build("comparison", "Competitive Positioning | InfoBeans QAVA",
                         "Where QAVA sits next to record and playback tools and test management platforms, category by category.",
                         body))

    # ══════════════════════════════════════════════════════════ SECURITY ═════
    # 2026-11-25 reorder + redesign, direct feedback: the compliance-grade
    # controls now lead -- a visitor's first impression should be "here's what
    # we actually do", not a Q&A list -- and the heading carries the
    # confidence statement itself rather than a neutral description. We don't
    # carried InfoBeans' certifications yet (added 2026-11-30, see SEC_CERTS), so
    # this makes a true claim ("live in the platform today"). Second pass,
    # same day: dropped the tinted band container (read as generic/AI-made)
    # and shortened the subtitle, which was wrapping to three lines and
    # leaving the hero visibly empty on a wide screen.
    body = page_head(
        "Security &amp; Architecture",
        "Enterprise security. Built into every layer.",
        "QAVA is designed to protect your enterprise data, control who can access it, and secure every connection across your testing lifecycle. From user permissions and data protection to Oracle Fusion integrations, security is built into how the platform operates.",
        ICP) + f"""
<section class="offer-zone" id="certifications">
  <div class="section-inner">
    {zone("", "InfoBeans is certified where it counts.", "InfoBeans is certified to seven management-system and assurance standards covering how InfoBeans secures information, governs AI, delivers quality and looks after people and the environment.")}
    {security_certifications()}
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("", "Security by design. Controls you can see.", "A closer look at the safeguards that help protect your data, govern access and maintain control across your QAVA environment.")}
    {security_governance()}
  </div>
</section>

<section class="offer-zone sec-last-zone">
  <div class="section-inner">
    {zone("Straight answers", "The questions we get asked most", "Asked in roughly this order by every security reviewer so far.")}
    {security_ledger()}
    <p class="sec-foot">This describes how the platform is built today. For a due diligence packet, ask and we will send the real document rather than leaving you to take a web page's word for it.</p>
  </div>
</section>

{proof(1)}

{cta("Send this to your security reviewer",
     "This page is meant to be forwarded. If your reviewer needs the architecture diagram or a completed questionnaire, ask and we will send them.",
     "Request the security pack", 1)}
"""
    written.append(build("security", "Security &amp; Architecture | InfoBeans QAVA",
                         "Where the InfoBeans Oracle Fusion platform runs, what data leaves your environment, and where a human has to sign off.",
                         body))

    # ══════════════════════════════════════════════════════════ SITEMAP ══════
    # Built from NAV_GROUPS/NAV_SINGLES rather than a hand-kept list, so it
    # can't drift from the real nav the way docs/architecture/sitemap.md once
    # could -- adding or renaming a page in NAV_GROUPS updates this for free.
    sitemap_r = rel(1)  # this page is built at depth 1, same as /security/, /contact/, etc.

    def sitemap_group(label, items):
        links = "".join(
            f'<li><a href="{sitemap_r}{slug + "/" if slug else ""}" class="inline-link">{name}</a></li>'
            for slug, name, *_ in items
        )
        return f'<div class="zone-head"><h2 style="font-size:20px;margin-bottom:10px;">{label}</h2></div><ul class="prose" style="list-style:none;padding:0;">{links}</ul>'

    sitemap_sections = "".join(
        f'<div>{sitemap_group(label, items)}</div>'
        for label, items in nav_groups
    )
    body = page_head(
        "Sitemap",
        "Every page on this site",
        "The same structure as the navigation above, plus the few pages that are footer-only.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    <div class="steps-grid" style="grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:32px 40px;align-items:start;">
      <div>{sitemap_group("Home", [("", "Home")])}</div>
      {sitemap_sections}
      <div>{sitemap_group("Company", [
          *[(slug, label) for slug, label in nav_singles],
          ("contact", "Contact"),
      ])}</div>
    </div>
  </div>
</section>
"""
    written.append(build("sitemap", "Sitemap | InfoBeans QAVA",
                         "Every page on the InfoBeans QAVA site, grouped the same way as the navigation.",
                         body))

    # Resources & Documentation page removed on request (2026-09-25), along
    # with its methodology section and every link to it.

    # ═════════════════════════════════════════════ 26D RELEASE ADVISORY ═════
    # Every figure and every listed change is computed at build time from
    # data/event_catalogue/26D/catalogue.json (the verified public 26D dataset
    # behind the booth page), never typed in by hand.
    import os, json as _json, html as _html
    from collections import Counter as _Counter
    _cat = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                                        "data", "event_catalogue", "26D", "catalogue.json"), encoding="utf-8"))
    _rows = _cat["changes"]
    _e = _html.escape
    _n = len(_rows)
    _redwood = sum(1 for x in _rows if x["is_redwood"])
    _ai = sum(1 for x in _rows if x["is_ai_related"])
    _agentic = [x for x in _rows if x["is_agentic"]]
    _optin = sum(1 for x in _rows if x["opt_in_required"])
    _optin_end = [x for x in _rows if x["opt_in_ends_26d"]]

    def _bars(pairs):
        m = max(n for _, n in pairs) or 1
        return "".join(
            f'<div class="advisory-bar"><div class="advisory-bar-label">{_e(a)}</div>'
            f'<div class="advisory-bar-track"><div class="advisory-bar-fill" style="width:{n / m * 100:.0f}%"></div></div>'
            f'<span class="advisory-bar-count">{n}</span></div>' for a, n in pairs)

    def _link(x):
        return f'<a href="{_e(x["oracle_url"])}" class="inline-link" target="_blank" rel="noopener">Oracle page &rarr;</a>'

    def _table(rows, cols):
        head = "".join(f"<th>{c}</th>" for c, _ in cols)
        body_rows = "".join("<tr>" + "".join(f"<td>{fn(x)}</td>" for _, fn in cols) + "</tr>" for x in rows)
        return f'<div class="adv-table-wrap"><table class="adv-table"><thead><tr>{head}</tr></thead><tbody>{body_rows}</tbody></table></div>'

    _cols = [("Change", lambda x: _e(x["name"])), ("Pillar", lambda x: _e(" / ".join(x["pillars"]))),
             ("Area", lambda x: _e(x["product_area"])), ("Oracle enablement", lambda x: _e(x["oracle_enablement"])),
             ("Source", _link)]

    # By pillar
    _pillar_cards = ""
    for _pl, _label in (("ERP", "ERP"), ("SCM", "Supply Chain"), ("HCM", "HCM")):
        _s = [x for x in _rows if _pl in x["pillars"]]
        _top = ", ".join(f"{_e(a)} ({n})" for a, n in _Counter(x["product_area"] for x in _s).most_common(3))
        _pillar_cards += (
            f'<div class="step-card"><div class="step-title">{_label}: {len(_s)} changes</div>'
            f'<div class="step-desc">{sum(x["is_redwood"] for x in _s)} Redwood, {sum(x["is_ai_related"] for x in _s)} AI related, '
            f'{sum(x["opt_in_required"] for x in _s)} opt in.<br>Most changes in: {_top}.</div></div>')

    # Enablement and Oracle impact scale
    _enab_map = {"Setup Required": "Setup required", "Potential Setup": "Potential setup", "Opt In": "Opt in",
                 "Opt In plus Setup": "Opt in plus setup", "Opt In | Setup Required": "Opt in plus setup",
                 "Not specified by Oracle": "Not specified by Oracle"}
    _enab = _Counter(_enab_map.get(x["oracle_enablement"], "Other technical step") for x in _rows).most_common()
    _impact = _Counter(x["oracle_impact"] for x in _rows).most_common()

    # Agents: up to 8 per pillar so the sample is not all one pillar
    _agent_sample = []
    for _pl in ("ERP", "SCM", "HCM"):
        _agent_sample += [x for x in _agentic if x["pillars"][0] == _pl][:8]
    # Oracle publishes some agents under the same title in different modules; a repeated title carries its module so two cards never read as one.
    _agent_name_count = _Counter(x["name"] for x in _agent_sample)
    _agent_tiles = "".join(
        f'<div class="ai-tile"><div class="ai-tile-top"><span class="ai-tile-ic">{LINE_ICONS["sparkle"]}</span>'
        f'<span class="ai-tile-mod">{_e(x["pillars"][0])}{(" &middot; " + _e(x["module"])) if _agent_name_count[x["name"]] > 1 and x.get("module") else ""}</span></div><div class="ai-tile-name">{_e(x["name"])}</div></div>'
        for x in _agent_sample)

    # Larger scale
    _large = [x for x in _rows if x["oracle_impact"] == "Larger scale"]
    _large_wf = [x for x in _large if x["needs_workflow_review"]]

    # Geography and tax
    _geo = _Counter(g for x in _rows for g in x["geo_signal"]).most_common(10)
    _tax = [x for x in _rows if x["tax_signal"]]

    # Default triage rule (before applying your scope)
    _full = [x for x in _rows if x["oracle_impact"] == "Larger scale" or x["needs_workflow_review"]]
    _full_ids = {x["id"] for x in _full}
    _spot = [x for x in _rows if x["id"] not in _full_ids and (
        x["opt_in_required"] or x["is_redwood"] or x["oracle_enablement"] in ("Setup Required", "Potential Setup"))]
    _spot_ids = {x["id"] for x in _spot}
    _mon = [x for x in _rows if x["id"] not in _full_ids and x["id"] not in _spot_ids]

    body = page_head(
        "26D Release Advisory",
        "What's in Oracle Cloud 26D, and what it means for testing",
        "Built from Oracle's own 26D readiness documents, the same way our platform reads every quarterly release: what changed, what's AI, what's opt in, and what that means for your regression suite.",
        ICP) + f"""
<section class="offer-zone">
  <div class="section-inner">
    {zone("The scale", "Another big quarter, read change by change", "Every figure below is counted from the Oracle 26D readiness documents we have verified ourselves, each change linked back to its Oracle page.")}
    <div class="case-kpi-row">
      <div class="case-kpi"><div class="v">{_n}</div><div class="l">Oracle 26D changes across ERP, SCM and HCM, each traceable to an Oracle readiness page</div></div>
      <div class="case-kpi"><div class="v">{_redwood}</div><div class="l">flagged as Redwood UI changes</div></div>
      <div class="case-kpi"><div class="v">{_ai}</div><div class="l">AI related, of which {len(_agentic)} are agents or assistants</div></div>
      <div class="case-kpi"><div class="v">{_optin}</div><div class="l">opt in features, {len(_optin_end)} of them with the opt in window closing at 26D</div></div>
    </div>
    <p class="prose">These counts cover the ERP, SCM and HCM readiness documents plus the cross-cutting platform and AI changes. Customer Experience (CX) and Enterprise Performance Management (EPM) 26D content has not been verified by us yet, so it is not counted here. Oracle does not publish one master change count, so treat these as our verified count rather than an official Oracle total.</p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("By pillar", "Where each Oracle pillar lands", f"A change can be listed under more than one pillar, so the three totals add up to more than {_n}.")}
    <div class="steps-grid three">{_pillar_cards}</div>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("Where it lands", "Which product areas carry this release", "The twelve product areas with the most 26D changes.")}
    <div class="advisory-bars">{_bars(_Counter(x["product_area"] for x in _rows).most_common(12))}</div>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("What it takes to adopt", "How much of this needs action from your team", "Oracle's own enablement label for each change, and Oracle's own scale rating where it gave one.")}
    <div class="adv-two-col">
      <div><div class="calc-result-label" style="margin-bottom:10px">Enablement, as Oracle labels it</div><div class="advisory-bars">{_bars(_enab)}</div></div>
      <div><div class="calc-result-label" style="margin-bottom:10px">Oracle's scale rating</div><div class="advisory-bars">{_bars(_impact)}</div></div>
    </div>
    <p class="prose">"Not classified by Oracle" means the readiness document gives no scale rating. We do not guess one.</p>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("New AI capability this quarter", f"{len(_agentic)} AI agents and assistants that need an owner, not a checkbox", f"A sample of {len(_agent_sample)} of the {len(_agentic)} agentic changes. Each one needs a decision from whoever owns the process: who may use it, what data it can see and how its output is reviewed.")}
    <div class="ai-grid">{_agent_tiles}</div>
    <p class="prose" style="margin-top:14px"><a href="../event-26d-impact/" class="inline-link">Filter all {len(_agentic)} by your pillars and modules &rarr;</a></p>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("The opt in window", f"{len(_optin_end)} opt in features close their window with 26D", "After that they are on for everyone, whether or not they were reviewed. Each row links to Oracle's own page.")}
    {_table(_optin_end, _cols)}
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("The bigger changes", f"{len(_large)} changes Oracle rates as larger scale", f"{len(_large_wf)} of them also touch workflow or approval behaviour, which is where regression usually breaks first.")}
    {_table(_large_wf, _cols)}
    <details class="calc-method"><summary class="calc-result-label" style="cursor:pointer">Show all {len(_large)} larger scale changes</summary>{_table(_large, _cols)}</details>
  </div>
</section>

<section class="offer-zone" style="background:var(--gray-bg)">
  <div class="section-inner">
    {zone("Geography and tax", "Country specific and tax changes", f"{len(_rows) - sum(1 for x in _rows if x['geo_signal'])} changes apply globally. {sum(1 for x in _rows if x['geo_signal'])} name a specific country, and {len(_tax)} carry a tax signal. Read from the wording in Oracle's documents, not an Oracle field.")}
    <div class="advisory-bars">{_bars(_geo)}</div>
  </div>
</section>

<section class="offer-zone">
  <div class="section-inner">
    {zone("How we would triage your regression suite for this", "Three tiers, not one blanket retest", f"The same triage our platform runs before a quarterly release reaches your test plan. The counts below use a default rule across all {_n} changes, before your own scope is applied.")}
    <div class="steps-grid three">
      <div class="step-card"><div class="step-ic">{LINE_ICONS["target"]}</div><div class="step-title">Needs full regression: {len(_full)}</div><div class="step-desc">Oracle rates it larger scale, or it changes workflow or approval behaviour. Real test coverage before sign off, in any module you run.</div></div>
      <div class="step-card"><div class="step-ic">{LINE_ICONS["search"]}</div><div class="step-title">Worth a spot check: {len(_spot)}</div><div class="step-desc">Opt in, setup required or potential setup, or a Redwood UI change. Your existing coverage likely still holds but is worth confirming once.</div></div>
      <div class="step-card"><div class="step-ic">{LINE_ICONS["pulse"]}</div><div class="step-title">Monitor only: {len(_mon)}</div><div class="step-desc">No setup, no workflow impact, no Redwood change. Tracked, not tested. Anything outside the modules you run drops here too.</div></div>
    </div>
    <p class="prose" style="margin-top:18px">Applied to your own module list, these numbers shrink. <a href="../event-26d-impact/" class="inline-link">Open the 26D Release Impact page &rarr;</a></p>
  </div>
</section>

{proof(1)}

{cta("Get the module by module version for your own scope",
     "Send your module list and we will map 26D against what you actually run, not a generic three pillar summary.",
     "Request the full advisory", 1,
     secondary=("See how quarterly release validation works", "release-validation/"))}
"""
    written.append(build("release-advisory-26d", "Oracle Cloud 26D Release Advisory | InfoBeans QAVA",
                         "Scale, pillar and product area breakdown, AI agents, opt in windows, larger scale changes and triage for Oracle Cloud 26D, and how InfoBeans would triage it against a real regression suite.",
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
      <div class="step-card"><div class="step-ic">{LINE_ICONS["user-check"]}</div><div class="step-title">A short call</div><div class="step-desc">Your release cadence, which pillars are in scope, and where testing is actually hurting. Thirty minutes, your architect and QA lead welcome.</div></div>
      <div class="step-card"><div class="step-ic">{LINE_ICONS["play"]}</div><div class="step-title">We run something real</div><div class="step-desc">Your release notes through the impact analysis, or one pillar through test generation. Your material, not a sample.</div></div>
      <div class="step-card"><div class="step-ic">{LINE_ICONS["scale"]}</div><div class="step-title">You judge the output</div><div class="step-desc">We walk through what it found, what it missed, and what it flagged for a human. You decide from that whether a pilot is worth it.</div></div>
    </div>
    <div class="contact-row">
      <a href="mailto:oracle.ai@infobeans.com" class="btn btn-red" style="padding:13px 30px;">Email us at oracle.ai@infobeans.com</a>
      <span class="contact-note">Evaluating for a security review instead? The <a href="../security/">security and architecture page</a> is built to be forwarded.</span>
    </div>
  </div>
</section>

{proof(1)}

{cta("Or just send the release notes",
     "If a call is premature, send the readiness document for your next Oracle release and we will come back with the impact analysis.",
     "Email oracle.ai@infobeans.com", 1, href="mailto:oracle.ai@infobeans.com")}
"""
    written.append(build("contact", "Contact | InfoBeans QAVA",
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
        return dict(theme=theme, headline=headline, platform=platform, region=region, kpi=kpis[0], body=f"""<div class="case-full">
      <div class="case-eyebrow-row">
        <span class="case-eyebrow-tag">Case study</span>
        <span class="case-eyebrow-tag">{theme}</span>
      </div>
      <h2 class="case-headline">{headline}</h2>
      <p class="case-sub">{sub}</p>
      <div class="case-overview">
        <div><span class="case-ov-label">Platform</span><span class="case-ov-value">{platform}</span></div>
        {f'<div><span class="case-ov-label">Region</span><span class="case-ov-value">{region}</span></div>' if region else ""}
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
    </div>""")

    # 2026-09-25, direct request: "case studies should be like tiles which
    # can be clicked and then details open". Each study is now a tile
    # (brand-colored screen header, theme, headline, its first KPI, scope)
    # and a native <dialog> holding the full, unchanged write-up. nav.js's
    # [data-case-open] block opens it (and honors a #case-N deep link);
    # without JS the tile is a plain anchor to the dialog's id, and the
    # dialogs are rendered as normal page sections by a <noscript> style, so
    # nothing becomes unreachable.
    CASE_TILE_MEDIA = [
        ("c1", "../assets/product-program-dashboard.png"),
        ("c2", "../assets/product-test-execution-view.png"),
        ("c3", "../assets/product-release-impact-heatmap.png"),
        ("c4", "../assets/variant-estimate-view.png"),
        ("c5", "../assets/product-implementation-view.png"),
        ("c6", "../assets/product-release-validation-view.png"),
    ]
    # 2026-09-25, direct request: "make it look relatable and humane". Each
    # study now reads from the team's side -- what the pressure felt like,
    # who it landed on, what changed in their week -- instead of a delivery
    # report. Facts, figures and quotes are unchanged; the three studies
    # built from testimonial quotes (4-6) still carry only the quote's own
    # numbers, no invented region, counts or incidents.
    case_studies = [
        case_study(
            "AI assisted implementation",
            "How a consumer goods manufacturer took a three pillar Fusion rollout from 8 months to 5",
            "A fixed go live date, three pillars and a testing plan the steering committee already thought was too tight. Here is how the team got there with time to spare.",
            "Oracle Fusion Cloud (Financials, Procurement, Supply Chain)",
            "North America",
            "120 integrations &middot; ~90 reports &middot; ~40 extensions",
            [("8 months &rarr; 5 months", "requirements to go live"),
             ("3 weeks &rarr; 4 days", "first FDD draft"),
             ("7 months &rarr; under 3", "SIT, E2E and UAT combined"),
             ("120 / 90 / 40", "integrations / reports / extensions")],
            "The go live date was set and wasn't going to move. Every week the functional leads spent drafting FDDs was a week nobody could start writing tests, and the first drafts took about three weeks. Configuration for new business units and legal entities kept throwing up gaps once SIT had already begun, which meant the same people were fixing setup and testing it at the same time. Testing alone was budgeted at seven months, and the steering committee had already said out loud that it looked tight.",
            "We started all three workstreams from the same requirements and the same Oracle process list, so nobody was waiting on anybody else's spreadsheet. The first FDD draft reached the functional leads in four days, and their job became reviewing and correcting it instead of writing it. New business unit and legal entity setup was checked before SIT, not during it. Test coverage for SIT, E2E and UAT came from that same baseline, so each phase opened with its scope already agreed.",
            "Reviewing a new legal entity's setup turned up a tax registration setting that didn't match its country. Nobody had to find it the hard way, days into SIT, as a transaction that wouldn't post.",
            "Requirements to go live took five months instead of eight, and combined testing took under three months against the seven budgeted. The go live date held, and for once the program went into cutover with time in hand rather than borrowed.",
            ("Our scope included Financials, 120 integrations, nearly 40 extensions and about 90 reports. We had budgeted seven months for combined testing. We finished in under three. That was a big difference for the program.",
             "IT Program Director", "Leading consumer goods manufacturer, Fusion ERP rollout"),
        ),
        case_study(
            "Agentic regression",
            "How agents took over regression for a building products distributor, cut the effort 60% and caught a shipping defect first",
            "Every release used to mean ten weeks of the same manual regression. Now it runs overnight, and it found a problem a person walking through screens would most likely have missed.",
            "Oracle Fusion SCM + Order Management",
            "Europe",
            "70 integrations &middot; ~55 reports &middot; ~35 extensions",
            [("60%", "less regression effort per release"),
             ("10 weeks &rarr; under 4", "regression cycle"),
             ("Weeks earlier", "than the defect would otherwise have surfaced"),
             ("100%", "in scope coverage held, not traded for speed")],
            "Every quarterly release, the same team walked through the same Supply Chain and Order Management scenarios by hand, and it took close to ten weeks. By the time they finished, the next release was already on its way. The problems that worried them most were the quiet ones, like a status that changes with no document behind it, because nothing in a manual walkthrough makes you stop and look.",
            "Regression now runs overnight from a script library the team builds on release after release, instead of starting again each time. When a screen changes and a step can't find what it expects, a fix is proposed and waits for someone to approve it, so nobody spends the morning chasing a broken run. Real failures arrive already sorted by cause, so the team's time goes on the few things that need a person.",
            "One overnight run flagged an order that had moved to Shipped with no bill of lading ever created. Normally nobody would notice until a customer or an auditor asked for the document weeks later. It was traced to an integration issue and fixed before the release went out.",
            "The regression cycle went from close to ten weeks to under four, and the team still tests everything in scope. What changed most for them was getting their weeks back.",
            ("Our regression cycle used to take close to 10 weeks. It is now under four. We are also finding issues earlier, including problems in business processes that would have been difficult to catch later.",
             "QA Director", "Leading building products distributor, Fusion SCM and Order Management"),
        ),
        case_study(
            "Oracle AI adoption",
            "How a contract manufacturing group now adopts Oracle's new AI features in the quarter they ship",
            "They run the same Oracle stack as their largest competitor, and they kept watching that competitor use new features months earlier. Now they adopt them in the quarter they ship.",
            "Oracle Fusion SCM, Order Management, Procurement",
            "Two continents (APAC + North America)",
            "80 integrations &middot; ~65 reports &middot; ~55 extensions",
            [("3 to 4 months &rarr; same quarter", "gap to adopting new Oracle capability"),
             ("3 days", "to turn Oracle's readiness doc into a mapped impact plan"),
             ("80 / 65 / 55", "integrations / reports / extensions"),
             ("0", "releases reaching users unverified")],
            "Someone had to read Oracle's quarterly readiness document and work out what it meant for them, on top of running the business across two continents. It was nobody's full time job, so it always came last. New capability, including Oracle's own AI features, reached them three to four months after their biggest competitor on the same Oracle stack was already using it. It wasn't a technology gap, just a time gap.",
            "Each quarterly release is now read in full and mapped to the modules they actually run, usually within three days of Oracle publishing it. The team starts the quarter knowing what changed and what to test. Their existing regression suite is reused rather than rewritten, so trying a new feature takes a few days instead of turning into a project of its own.",
            "A Supply Chain Planning AI feature from a recent quarterly update was evaluated and switched on in the same quarter it shipped, instead of joining a queue of three to four months.",
            "The gap to their largest competitor went from three to four months to the same quarter a feature ships. The team now goes into each release knowing what is coming, not finding out halfway through.",
            ("We used to be three to four months behind when adopting new Procurement and Supply Chain capabilities. Now we can assess and test them in the same quarter they are released. That has made a real difference to the business.",
             "VP, Procurement", "Leading contract manufacturing group, Fusion SCM across two continents"),
        ),
        case_study(
            "Lower testing cost",
            "How a Fortune 500 industrial parts distributor cut its Fusion testing spend by about $500K a year",
            "Their CFO could see that testing cost a lot, but not where the money went. Now it costs less than half as much, and every hour can be accounted for.",
            "Oracle Fusion Cloud",
            None,
            "Recurring Fusion regression and release testing",
            [("$900K &rarr; about $400K", "annual Fusion testing spend"),
             ("About $500K", "saved every year"),
             ("~55%", "lower testing cost"),
             ("By module", "where the testing effort now goes, release by release")],
            "Fusion testing cost close to $900,000 a year, mostly people repeating the same regression by hand every quarterly release. In the budget it was a single line. When the finance team asked which modules or releases were driving it, nobody could say, so there was no safe way to spend less without taking on risk.",
            "Regression moved onto a reusable script library that runs on its own, so each release builds on the last one's work instead of repeating it. Every run is recorded against the module and the release it covers. For the first time, the finance team could open a report and see where the testing effort actually goes.",
            None,
            "Annual testing spend dropped from close to $900,000 to about $400,000, a saving of about $500,000 a year. Just as important to the CFO, the remaining spend can now be explained line by line.",
            ("We were spending close to $900,000 a year on Fusion testing. That is down by about $500,000, and we have far better visibility now into where the effort actually goes.",
             "Chief Financial Officer", "Fortune 500 industrial parts distributor"),
        ),
        case_study(
            "Regression across HCM and ERP",
            "How a BFSI group cut full HCM and ERP regression from 11 weeks to about 4, and kept it there",
            "For a regulated financial group, testing everything is not optional. The question was how to do it without it taking most of every quarter.",
            "Oracle Fusion HCM + ERP",
            None,
            "Full regression across HCM and ERP",
            [("11 weeks &rarr; about 4", "full regression cycle"),
             ("~64%", "shorter regression"),
             ("Held", "in the quarterly releases that followed"),
             ("HCM + ERP", "covered by one regression suite")],
            "Full regression across HCM and ERP took close to eleven weeks. For a group that answers to regulators, cutting corners on testing wasn't an option, so every quarterly release became a squeeze. The QA team kept being asked to choose between testing everything and staying on the release calendar, and neither answer was a good one.",
            "HCM and ERP regression was built once, as one suite that runs on its own, instead of being planned and walked through by hand every cycle. When a screen changed and a step couldn't find what it expected, a fix was proposed and held until someone on the team approved it. Nothing changed without a person agreeing to it.",
            None,
            "Full regression now takes about four weeks instead of close to eleven, and it has stayed that way in every release since. The team no longer has to pick between thorough and on time.",
            ("Testing was one of the biggest workstreams in our Fusion HCM and ERP program. Our full regression used to take close to 11 weeks. We now complete it in about four weeks, and we have seen the same improvement in the releases that followed.",
             "Head of QA", "Leading BFSI group"),
        ),
        case_study(
            "Release impact, known early",
            "How a public sector agency uses generative AI to read each Oracle release before planning starts",
            "They used to find out how big a release really was once the plan was already agreed. Now they know before the planning meeting.",
            "Oracle Fusion Financials, Procurement, HCM",
            None,
            "Quarterly release validation across three pillars",
            [("Before planning", "release impact known, not after planning has started"),
             ("70%", "faster release validation"),
             ("3 pillars", "Financials, Procurement and HCM mapped every release")],
            "Each quarterly release was reviewed by hand. By the time the team understood what had changed across Financials, Procurement and HCM, release planning had usually started, so the real amount of testing only became clear after dates had been promised. For a public agency with fixed budgets and busy teams, that meant a lot of awkward conversations about scope.",
            "Every quarterly release is now read and mapped to the modules the agency actually runs as soon as Oracle publishes it. The result is a plain list of what changed and what needs testing, ready before anyone sits down to plan.",
            None,
            "Release validation is about 70% faster, and the team goes into planning already knowing what changed and how much testing it will take. The plan they agree is one they can actually keep.",
            ("Before a release, we now know much earlier what has changed across Financials, Procurement and HCM and what we need to test. Earlier, we often found out how much work was involved only after the release planning had started.",
             "Director of Applications", "Public sector agency"),
        ),
    ]
    case_tiles, case_dialogs = [], []
    for i, cs in enumerate(case_studies, 1):
        tone, img = CASE_TILE_MEDIA[i - 1]
        case_tiles.append(f"""<a class="case-tile case-tile-{tone}" href="#case-{i}" data-case-open="case-{i}">
      <div class="case-tile-media"><img src="{img}" alt="" loading="lazy" /></div>
      <div class="case-tile-body">
        <div class="case-tile-theme">{cs['theme']}</div>
        <h3 class="case-tile-h">{cs['headline']}</h3>
        <div class="case-tile-meta">{cs['platform']}{f" &middot; {cs['region']}" if cs['region'] else ""}</div>
        <div class="case-tile-kpi"><b>{cs['kpi'][0]}</b><span>{cs['kpi'][1]}</span></div>
        <span class="case-tile-cta">Read the case study {LINE_ICONS["arrow"]}</span>
      </div>
    </a>""")
        case_dialogs.append(f"""<dialog class="case-dialog" id="case-{i}" aria-label="{cs['theme']} case study">
      <button type="button" class="case-dialog-close" data-case-close aria-label="Close">{LINE_ICONS["close"]}</button>
      {cs['body']}
    </dialog>""")
    case_studies_html = f"""<div class="case-tiles">{"".join(case_tiles)}</div>
    <noscript><style>.case-dialog{{display:block;position:static;margin:48px 0 0;max-width:none;border:0;padding:0;background:none}}.case-dialog-close{{display:none}}</style></noscript>
    {"".join(case_dialogs)}"""
    body = page_head(
        "Case Studies",
        "Six Oracle Fusion engagements, start to finish",
        "Faster implementations, fewer surprises in testing and Oracle's new AI features adopted sooner. Each one covers the challenge, the work and the result, with arithmetic you can check.",
        "") + f"""
<section class="offer-zone case-studies-list">
  <div class="section-inner">
    {zone("", "Six engagements close to your own scope", "Different Oracle pillars, different regions, different scale. Open any one for the challenge, the work and the result.")}
    {case_studies_html}
  </div>
</section>

{proof(1)}
{security_teaser(1)}

{cta("Tell us your scope, we'll tell you which profile fits",
     "Send your module list, integration count and region. We will tell you honestly which of these is closest to your situation and where it differs.",
     "Compare against your scope", 1)}
"""
    written.append(build("case-studies", "Case Studies | InfoBeans QAVA",
                         "Six anonymized Oracle Fusion engagement profiles, baseline versus result, across different scopes and regions.",
                         body))

    return written
