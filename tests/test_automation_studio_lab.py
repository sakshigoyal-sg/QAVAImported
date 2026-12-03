"""Enterprise lab: the hard cases of a Fusion-style page, in real Chromium, with no Oracle pod.

Each test's first docstring line reads ``Area: what is proven``. ``scripts/studio_lab_report.py`` turns
the results into the "proven vs not proven" table (docs/architecture/automation-studio/21-...).
``LIMITS`` lists what the lab deliberately does not prove, so the report cannot read as more than it is.

The pages are served by a tiny local HTTP server so that frames have real addresses and names.
"""
import hashlib
import http.server
import threading
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from core.automation_studio.engine import ResolvedStep  # noqa: E402
from core.automation_studio.playwright_driver import PlaywrightDriver  # noqa: E402

LIMITS = [
    ("Closed shadow roots", "Cannot be reached from outside, by design of the browser. QAVA clicks the host component "
                            "and says so; it cannot click or read parts inside."),
    ("Real Oracle Fusion / OIC pages", "Nothing here ran against a real pod. The pages imitate the patterns "
                                       "(frames, shadow DOM, overlays, virtual grids); they are not Fusion."),
    ("Real MFA / one-time codes", "Not automated, on purpose. A test can wait for a person or use a stored session."),
    ("Canvas, rich-text editors, clipboard", "Out of scope: no stable element to point at."),
    ("Visual comparison / OCR", "Not built: QAVA clicks elements, never pixel coordinates."),
    ("Cross-origin frames recorded by the extension", "A frame from another site is recorded by position only, "
                                                       "because the browser hides its name from the parent page."),
]

CSV = b"id,name\n1,Acme\n2,Globex\n"

PAGES = {
    "/shadow": """<!doctype html><title>Shadow</title><div id=log></div>
<script>
class Panel extends HTMLElement{constructor(){super();const r=this.attachShadow({mode:'open'});
 r.innerHTML='<h3>'+(this.getAttribute('heading')||'')+'</h3><button>Save</button>';
 r.querySelector('button').onclick=()=>{document.getElementById('log').textContent+=' saved:'+this.getAttribute('heading')}}}
customElements.define('x-panel',Panel);
class Outer extends HTMLElement{constructor(){super();this.attachShadow({mode:'open'}).innerHTML='<x-panel heading="Inner"></x-panel>'}}
customElements.define('x-outer',Outer);
class Locked extends HTMLElement{constructor(){super();const r=this.attachShadow({mode:'closed'});r.innerHTML='<button>Secret</button>';
 r.querySelector('button').onclick=()=>{document.getElementById('log').textContent+=' secret'}}}
customElements.define('x-locked',Locked);
</script>
<x-panel data-testid="billing" heading="Billing"></x-panel><x-panel data-testid="shipping" heading="Shipping"></x-panel>
<x-outer></x-outer><x-locked></x-locked>""",
    "/frames": """<!doctype html><title>Checkout</title><h1>Checkout</h1>
<iframe name="billing" title="Payments widget" src="/f/billing"></iframe>
<iframe name="shipping" title="Shipping widget" src="/f/shipping"></iframe>
<button id=swap onclick="var a=document.querySelector('[name=billing]'),b=document.querySelector('[name=shipping]');b.parentNode.insertBefore(b,a)">Swap frames</button>
<button id=rebuild onclick="var f=document.querySelector('[name=billing]');var n=document.createElement('iframe');n.name='billing';n.title='Payments widget';n.src='/f/billing';f.remove();setTimeout(function(){document.body.appendChild(n)},500)">Rebuild billing</button>""",
    "/frames-dup": """<!doctype html><title>Dup</title><iframe name="dup" src="/f/billing"></iframe><iframe name="dup" src="/f/shipping"></iframe>""",
    "/frames-nested": """<!doctype html><title>Nested</title><iframe name="outer" src="/f/outer"></iframe>""",
    "/f/billing": """<!doctype html><body><button onclick="document.getElementById('out').textContent='billing done'">Continue</button><p id=out></p>""",
    "/f/shipping": """<!doctype html><body><button onclick="document.getElementById('out').textContent='shipping done'">Continue</button><p id=out></p>""",
    "/f/outer": """<!doctype html><body><h2>Outer</h2><iframe name="inner" src="/f/shipping"></iframe>""",
    "/dynamic": """<!doctype html><title>Dynamic</title><div id=log></div><div id=host></div>
<script>
var r=Math.random().toString(16).slice(2,8);
setTimeout(function(){document.getElementById('host').innerHTML='<button id="btn-'+r+'" class="c-'+r+'" onclick="document.getElementById(\\'log\\').textContent+=\\' approved\\'">Approve</button>'},600);
</script>""",
    "/overlay": """<!doctype html><title>Overlay</title><div id=log></div>
<button onclick="document.getElementById('log').textContent+=' clicked'">Submit</button>
<div id=veil style="position:fixed;inset:0;background:rgba(255,255,255,.6);z-index:10">Loading...</div>
<script>if(location.search.indexOf('slow')>=0)setTimeout(function(){document.getElementById('veil').remove()},900)</script>""",
    "/states": """<!doctype html><title>States</title><button disabled>Locked</button><button style="display:none">Hidden</button>""",
    "/grid": """<!doctype html><title>Grid</title><div id=log></div>
<div id=vgrid style="height:200px;overflow:auto;border:1px solid #888"><div id=spacer style="height:30000px;position:relative"></div></div>
<script>
var g=document.getElementById('vgrid'),sp=document.getElementById('spacer');
function draw(){var first=Math.floor(g.scrollTop/30);sp.innerHTML='';
 for(var i=first;i<Math.min(1000,first+12);i++){var d=document.createElement('div');d.textContent='Row '+(i+1);d.setAttribute('role','row');
  d.style.cssText='position:absolute;top:'+(i*30)+'px;height:30px';d.onclick=function(){document.getElementById('log').textContent+=' opened:'+this.textContent};sp.appendChild(d)}}
g.onscroll=draw;draw();
</script>""",
    "/dialogs": """<!doctype html><title>Dialogs</title><div id=log></div>
<button onclick="document.getElementById('log').textContent+=confirm('Delete 3 rows?')?' deleted':' kept'">Delete rows</button>
<button onclick="alert('Saved');document.getElementById('log').textContent+=' notified'">Notify</button>
<button onclick="document.getElementById('log').textContent+=' name='+prompt('New name','x')">Rename</button>
<button onclick="document.getElementById('log').textContent+=' plain'">Plain</button>""",
    "/files": """<!doctype html><title>Files</title><div id=log></div>
<a href="/dl/report.csv">Export report</a>
<input type=file id=up multiple aria-label="Attachments" onchange="document.getElementById('names').textContent=Array.from(this.files).map(function(f){return f.name}).join(',')">
<p id=names></p>
<select id=m multiple aria-label="Colours"><option>Red</option><option>Green</option><option>Blue</option></select>""",
    "/dnd": """<!doctype html><title>DnD</title><div id=log></div>
<div id=card draggable=true style="width:90px;height:40px;background:#cde" ondragstart="event.dataTransfer.setData('text','Task A')">Task A</div>
<div id=zone style="margin-top:20px;width:200px;height:80px;border:2px dashed #888" ondragover="event.preventDefault()"
 ondrop="event.preventDefault();document.getElementById('log').textContent+=' dropped:'+event.dataTransfer.getData('text')">Done column</div>
<div id=knob style="margin-top:20px;width:40px;height:40px;background:#fc9;position:relative">Knob</div>
<div id=slot style="margin-top:20px;width:120px;height:60px;background:#eee">Slot</div>
<script>
var k=document.getElementById('knob'),down=false;
k.onmousedown=function(){down=true};
document.onmouseup=function(e){if(!down)return;down=false;var s=document.getElementById('slot').getBoundingClientRect();
 if(e.clientX>=s.left&&e.clientX<=s.right&&e.clientY>=s.top&&e.clientY<=s.bottom)document.getElementById('log').textContent+=' knob-in-slot'};
</script>""",
    "/ctx": """<!doctype html><title>Context</title><div id=log></div>
<div id=row role=row style="padding:8px;border:1px solid #888" oncontextmenu="event.preventDefault();document.getElementById('menu').style.display='block'">Invoice 1001</div>
<ul id=menu role=menu style="display:none"><li role=menuitem onclick="document.getElementById('log').textContent+=' rename-chosen'">Rename</li></ul>""",
    "/sso": """<!doctype html><title>App</title><div id=who>Signed out</div>
<button onclick="window.open('/sso/idp','idp','width=420,height=520')">Sign in with SSO</button>
<script>window.addEventListener('message',function(e){if(e.data==='authorized')document.getElementById('who').textContent='Signed in as dana'})</script>""",
    "/sso/idp": """<!doctype html><title>Identity provider</title><h1>Sign in</h1>
<button onclick="opener.postMessage('authorized','*');window.close()">Authorize</button>""",
}


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/dl/report.csv":
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", 'attachment; filename="report.csv"')
            self.send_header("Content-Length", str(len(CSV)))
            self.end_headers()
            self.wfile.write(CSV)
            return
        body = PAGES.get(path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture(scope="module")
def site():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture()
def lab(site, tmp_path):
    up = tmp_path / "uploads"
    up.mkdir()
    (up / "a.txt").write_text("a")
    (up / "b.txt").write_text("b")
    d = PlaywrightDriver(base_url=site, allowed_hosts=["127.0.0.1"], evidence_dir=tmp_path / "evidence",
                         headless=True, upload_root=up)
    def run(action, cands=None, value=None, frame="", timeout=4.0, retry=True, **kw):
        return d.perform(ResolvedStep(node_id="n", action=action, description=action, candidates=cands or [],
                                      frame_path=frame, value=value, timeout_seconds=timeout, **kw), allow_retry=retry)
    d.run = run
    d.open = lambda path: d.run("navigate", value=path)
    yield d
    d.close()


def role(r, name):
    return [{"strategy": "role", "value": f"{r}:{name}"}]


def css(sel):
    return [{"strategy": "css", "value": sel}]


def text_of(d, sel="#log", frame=""):
    scope = d._scope(frame)
    return scope.locator(sel).inner_text()


# ── shadow DOM ──────────────────────────────────────────────────────────────

def test_lab_shadow_nested_open_roots(lab):
    """Shadow DOM: an element inside two nested open shadow roots is found and clicked"""
    lab.open("/shadow")
    out = lab.run("click", css("x-outer button"))
    assert out.ok, out.message
    assert "saved:Inner" in text_of(lab)


def test_lab_shadow_identical_buttons_are_never_guessed(lab):
    """Shadow DOM: two components with the same 'Save' button are reported as ambiguous, not guessed"""
    lab.open("/shadow")
    out = lab.run("click", role("button", "Save"), retry=False)
    assert not out.ok and out.diagnosis and out.diagnosis["kind"] == "ambiguous"
    assert text_of(lab) == ""


def test_lab_shadow_host_context_picks_the_right_component(lab):
    """Shadow DOM: a locator anchored to the host component's test id clicks the right one of two identical buttons"""
    lab.open("/shadow")
    out = lab.run("click", [{"strategy": "within", "value": '[data-testid="billing"]::button:Save'}])
    assert out.ok, out.message
    assert text_of(lab).strip() == "saved:Billing"


def test_lab_shadow_closed_root_is_not_reachable(lab):
    """Closed shadow roots: the host component is reachable; parts inside are not found, and the failure points at a closed root"""
    lab.open("/shadow")
    assert lab.run("assert_visible", css("x-locked")).ok
    out = lab.run("click", css("x-locked button"), timeout=1.0)
    assert not out.ok and out.diagnosis and out.diagnosis["kind"] == "not_found"
    assert "closed shadow root" in out.diagnosis["text"] and "x-locked" in out.diagnosis["text"]
    assert "secret" not in text_of(lab)


# ── frames ──────────────────────────────────────────────────────────────────

def _continue_in(lab, frame):
    out = lab.run("click", role("button", "Continue"), frame=frame)
    assert out.ok, out.message
    return text_of(lab, "#out", frame)


def test_lab_frames_sibling_frames_by_name_title_and_address(lab):
    """Frames: sibling iframes with an identical 'Continue' button are told apart by name, title and address"""
    lab.open("/frames")
    assert _continue_in(lab, "name:shipping") == "shipping done"
    assert _continue_in(lab, "title:Payments%20widget") == "billing done"
    lab.open("/frames")
    assert _continue_in(lab, "src:%2Ff%2Fshipping") == "shipping done"


def test_lab_frames_old_position_paths_still_work(lab):
    """Frames: a recording made before frame identities (position 0, 1) still runs unchanged"""
    lab.open("/frames")
    assert _continue_in(lab, "1") == "shipping done"
    assert _continue_in(lab, "0") == "billing done"


def test_lab_frames_survive_reordering(lab):
    """Frames: when the page swaps its frames, a named frame is still the right one (a position is not)"""
    lab.open("/frames")
    assert lab.run("click", role("button", "Swap frames")).ok
    lab.page.wait_for_timeout(400)
    assert _continue_in(lab, "name:billing") == "billing done"
    lab.open("/frames")
    lab.run("click", role("button", "Swap frames"))
    lab.page.wait_for_timeout(400)
    assert _continue_in(lab, "0") == "shipping done"      # position 0 is now the other frame: why identity matters


def test_lab_frames_recreated_frame_is_found_again(lab):
    """Frames: a frame the page removes and builds again is found again after it appears"""
    lab.open("/frames")
    assert lab.run("click", role("button", "Rebuild billing")).ok
    out = lab.run("click", role("button", "Continue"), frame="name:billing", timeout=6.0)
    assert out.ok, out.message
    assert text_of(lab, "#out", "name:billing") == "billing done"


def test_lab_frames_two_frames_with_one_name_are_refused(lab):
    """Frames: two frames with the same name fail with a clear message instead of picking one"""
    lab.open("/frames-dup")
    out = lab.run("click", role("button", "Continue"), frame="name:dup", timeout=1.0)
    assert not out.ok and out.diagnosis["kind"] == "frame_ambiguous" and "matches 2 frames" in out.message


def test_lab_frames_missing_frame_is_named_in_the_failure(lab):
    """Frames: a frame that is not on the page is reported as the frame, not as a missing button"""
    lab.open("/frames")
    out = lab.run("click", role("button", "Continue"), frame="name:ledger", timeout=1.0)
    assert not out.ok and out.diagnosis["kind"] == "frame_not_found" and "ledger" in out.message


def test_lab_frames_nested_by_name(lab):
    """Frames: a frame inside a frame is reached by naming both"""
    lab.open("/frames-nested")
    assert _continue_in(lab, "name:outer/name:inner") == "shipping done"


# ── dynamic and asynchronous UI ─────────────────────────────────────────────

def test_lab_dynamic_ids_and_late_content(lab):
    """Dynamic UI: a button with a random id and class that appears after a delay is found by its role and name"""
    for _ in range(2):
        lab.open("/dynamic")
        out = lab.run("click", role("button", "Approve"), timeout=5.0)
        assert out.ok, out.message
        assert "approved" in text_of(lab)


def test_lab_overlay_clears_then_click_succeeds(lab):
    """Dynamic UI: a loading overlay that goes away is waited out; the click then lands"""
    lab.open("/overlay?slow")
    out = lab.run("click", role("button", "Submit"), timeout=6.0)
    assert out.ok, out.message
    assert "clicked" in text_of(lab)


def test_lab_overlay_that_stays_is_named_as_the_cause(lab):
    """Failure evidence: a click blocked by an overlay says another element is covering the target"""
    lab.open("/overlay")
    out = lab.run("click", role("button", "Submit"), timeout=1.0, retry=False)
    assert not out.ok and out.diagnosis["kind"] == "covered"
    assert "covering" in out.message
    assert text_of(lab) == ""


def test_lab_disabled_and_hidden_are_told_apart(lab):
    """Failure evidence: a disabled button and a hidden one are reported differently from one that is missing"""
    lab.open("/states")
    assert lab.run("click", role("button", "Locked"), timeout=1.0, retry=False).diagnosis["kind"] == "disabled"
    hid = lab.run("click", [{"strategy": "css", "value": "button:has-text('Hidden')"}], timeout=1.0, retry=False)
    assert hid.diagnosis["kind"] == "hidden"
    gone = lab.run("click", role("button", "Nothing here"), timeout=1.0)
    assert gone.diagnosis["kind"] == "not_found"


def test_lab_page_that_differs_from_the_recording_is_named(lab):
    """Failure evidence: a step recorded on another page says the page is not the one it was recorded on"""
    lab.open("/states")
    out = lab.run("click", role("button", "Approve"), timeout=1.0,
                  recorded_page={"path": "/dynamic", "title": "Dynamic"})
    assert not out.ok and out.diagnosis["kind"] == "page_differs"
    assert "not the one this step was recorded on" in out.message


# ── virtual grid ────────────────────────────────────────────────────────────

def test_lab_virtual_grid_scroll_then_open_a_far_row(lab):
    """Virtual grid: a row that does not exist until the list is scrolled can be reached by scrolling the list"""
    lab.open("/grid")
    assert not lab.run("click", role("row", "Row 900"), timeout=0.5).ok
    out = lab.run("scroll", css("#vgrid"), value="bottom")
    assert out.ok, out.message
    out = lab.run("click", role("row", "Row 1000"))
    assert out.ok, out.message
    assert "opened:Row 1000" in text_of(lab)


def test_lab_scroll_by_pixels_and_into_view(lab):
    """Scrolling: scroll by an amount moves the list; scroll-to-element brings an element into view"""
    lab.open("/grid")
    before = lab.page.evaluate("document.getElementById('vgrid').scrollTop")
    assert lab.run("scroll", css("#vgrid"), value="down:600").ok
    assert lab.page.evaluate("document.getElementById('vgrid').scrollTop") == before + 600
    assert lab.run("scroll", value="bottom").ok       # page-level scroll without a target
    assert lab.run("scroll_into_view", role("row", "Row 21")).ok


# ── dialogs ─────────────────────────────────────────────────────────────────

def test_lab_dialog_armed_accept_answers_a_confirm(lab):
    """Dialogs: a confirm is accepted when the test says so, and its text is kept as evidence"""
    lab.open("/dialogs")
    assert lab.run("handle_dialog", value="accept").ok
    out = lab.run("click", role("button", "Delete rows"))
    assert out.ok, out.message
    assert "deleted" in text_of(lab)
    assert out.detail["dialogs"][0]["message"] == "Delete 3 rows?" and out.detail["dialogs"][0]["answer"] == "accepted"


def test_lab_dialog_armed_dismiss_answers_a_confirm(lab):
    """Dialogs: a confirm is cancelled when the test says so"""
    lab.open("/dialogs")
    lab.run("handle_dialog", value="dismiss")
    assert lab.run("click", role("button", "Delete rows")).ok
    assert "kept" in text_of(lab)


def test_lab_dialog_unanswered_confirm_fails_the_step(lab):
    """Dialogs: a confirm nobody planned for is cancelled and FAILS the step, never passes silently"""
    lab.open("/dialogs")
    out = lab.run("click", role("button", "Delete rows"))
    assert not out.ok and out.diagnosis["kind"] == "dialog_unanswered"
    assert "Delete 3 rows?" in out.message and out.detail["dialogs"][0]["answer"] == "dismissed"
    assert "kept" in text_of(lab)


def test_lab_dialog_alert_is_accepted_and_recorded(lab):
    """Dialogs: an alert (OK is its only answer) is accepted and shown in the step's evidence"""
    lab.open("/dialogs")
    out = lab.run("click", role("button", "Notify"))
    assert out.ok and out.detail["dialogs"][0] == {"type": "alert", "message": "Saved", "armed": False, "answer": "accepted"}


def test_lab_dialog_prompt_takes_the_given_text(lab):
    """Dialogs: a prompt is answered with the text from the step"""
    lab.open("/dialogs")
    lab.run("handle_dialog", value="accept:Quarterly close")
    assert lab.run("click", role("button", "Rename")).ok
    assert "name=Quarterly close" in text_of(lab)


def test_lab_dialog_wrong_text_is_not_accepted(lab):
    """Dialogs: when the dialog's text is not what the test expects, it is cancelled and the step fails"""
    lab.open("/dialogs")
    lab.run("handle_dialog", value="accept", params={"message_contains": "Delete all invoices"})
    out = lab.run("click", role("button", "Delete rows"))
    assert not out.ok and "kept" in text_of(lab)
    assert "Delete all invoices" in out.detail["dialogs"][0]["problem"]


def test_lab_dialog_expected_but_missing_fails(lab):
    """Dialogs: an answer that was armed but whose dialog never appeared fails the step"""
    lab.open("/dialogs")
    lab.run("handle_dialog", value="accept")
    out = lab.run("click", role("button", "Plain"), timeout=1.0)
    assert not out.ok and out.diagnosis["kind"] == "dialog_missing"


# ── downloads, uploads, selects ─────────────────────────────────────────────

def test_lab_download_is_kept_with_name_size_and_hash(lab, tmp_path):
    """Downloads: a clicked export is saved and recorded by name, size and SHA-256"""
    lab.open("/files")
    out = lab.run("download", role("link", "Export report"), params={"filename_contains": "report"})
    assert out.ok, out.message
    d = out.detail
    assert d["filename"] == "report.csv" and d["bytes"] == len(CSV) and d["sha256"] == hashlib.sha256(CSV).hexdigest()
    assert (tmp_path / "evidence" / d["saved_as"]).read_bytes() == CSV
    assert out.extracted == "report.csv"


def test_lab_download_wrong_name_and_too_large_fail(lab):
    """Downloads: a file with the wrong name, or over the size limit, fails the step and is not kept"""
    lab.open("/files")
    bad = lab.run("download", role("link", "Export report"), params={"filename_contains": "invoice"})
    assert not bad.ok and "does not contain" in bad.message
    big = lab.run("download", role("link", "Export report"), params={"max_mb": 0.00001})
    assert not big.ok and "limit" in big.message


def test_lab_download_nobody_asked_for_is_cancelled(lab):
    """Downloads: a download the test did not ask for is cancelled and noted, not silently saved"""
    lab.open("/files")
    out = lab.run("click", role("link", "Export report"))
    lab.page.wait_for_timeout(300)
    nxt = lab.run("wait_idle")
    assert (out.detail or {}).get("cancelled_downloads") or (nxt.detail or {}).get("cancelled_downloads")


def test_lab_upload_several_files_and_pick_several_options(lab):
    """Uploads and lists: several files attach at once, and a multi-select takes several options"""
    lab.open("/files")
    assert lab.run("upload_file", [{"strategy": "label", "value": "Attachments"}], value="a.txt|b.txt").ok
    assert text_of(lab, "#names") == "a.txt,b.txt"
    assert lab.run("select", [{"strategy": "label", "value": "Colours"}], value="Red|Blue").ok
    assert lab.page.evaluate("Array.from(document.getElementById('m').selectedOptions).map(o=>o.text)") == ["Red", "Blue"]


# ── drag and drop, right click ──────────────────────────────────────────────

def test_lab_drag_and_drop_html5_and_pointer(lab):
    """Drag and drop: an HTML5 draggable card and a pointer-driven knob both reach their targets"""
    lab.open("/dnd")
    out = lab.run("drag_drop", [{"strategy": "text", "value": "Task A"}],
                  to_candidates=[{"strategy": "text", "value": "Done column"}])
    assert out.ok, out.message
    assert "dropped:Task A" in text_of(lab)
    out = lab.run("drag_drop", [{"strategy": "text", "value": "Knob"}], to_candidates=[{"strategy": "text", "value": "Slot"}])
    assert out.ok, out.message
    assert "knob-in-slot" in text_of(lab)


def test_lab_drag_to_a_missing_target_fails_clearly(lab):
    """Drag and drop: a drop target that is not there fails with that reason"""
    lab.open("/dnd")
    out = lab.run("drag_drop", [{"strategy": "text", "value": "Task A"}],
                  to_candidates=[{"strategy": "text", "value": "No such column"}], timeout=1.0, retry=False)
    assert not out.ok and "drop target was not found" in out.message


def test_lab_right_click_opens_a_context_menu(lab):
    """Right-click: a context menu opens on right-click and its item can be chosen"""
    lab.open("/ctx")
    assert lab.run("right_click", role("row", "Invoice 1001")).ok
    assert lab.run("click", role("menuitem", "Rename")).ok
    assert "rename-chosen" in text_of(lab)


# ── sign-in windows and expiring tokens ─────────────────────────────────────

def test_lab_sso_popup_signs_in_and_closes(lab):
    """Sign-in: an identity-provider popup opens, signs in, closes itself, and the main page shows the result"""
    lab.open("/sso")
    assert lab.run("click", role("button", "Sign in with SSO")).ok
    assert lab.run("wait_for_window", value="idp").ok
    assert lab.run("click", role("button", "Authorize")).ok
    assert lab.run("assert_text", css("#who"), expected="Signed in as dana").ok


def test_lab_expired_token_is_refreshed_and_the_call_repeated():
    """Sign-in: an API call answered 401 triggers a new sign-in call, and the original call then succeeds"""
    import httpx
    from test_automation_studio_engine import _defn, _lit, _req, _run_api
    state = {"token": None}

    def handler(request):
        if request.url.path == "/api/login":
            state["token"] = "fresh-token"
            return httpx.Response(200, json={"access_token": "fresh-token"})
        if request.headers.get("authorization") == f"Bearer {state['token']}" and state["token"]:
            return httpx.Response(200, json={"rows": 3})
        return httpx.Response(401, json={"error": "token expired"})
    nodes = [
        _req("first", method="GET", path="/data", expect_status="200,401"),
        {"id": "if", "type": "if", "condition": {"kind": "response_status_is", "status": "401"}, "then": [
            _req("login", method="POST", path="/login", body_type="json", body={"user": "svc"}, save_as="auth"),
            {"id": "tok", "type": "step", "action": "extract_response", "variable": "token",
             "params": {"source": "json", "path": "access_token", "response": "auth", "sensitive": True}},
            _req("again", method="GET", path="/data", headers={"Authorization": "Bearer ${token}"}),
        ], "else": []},
        {"id": "chk", "type": "step", "action": "assert_response", "match": "equals", "value": _lit("3"),
         "params": {"source": "json", "path": "rows"}},
    ]
    verdict, recs, _ = _run_api(_defn(nodes), handler)
    assert verdict.status == "PASSED", (verdict.reason, recs)
    assert [r["status"] for r in recs if r["node_id"] in ("first", "login", "again", "chk")] == ["PASSED"] * 4
