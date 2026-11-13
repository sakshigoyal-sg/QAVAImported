# QAVA Recorder (Chrome and Edge extension)

Records a business process in the browser for **QAVA Automation Studio**. The
recorded steps are converted by the QAVA server into the canonical QAVA test
format (`qava.flow/1`), edited in the side panel or the Studio, saved in the
project's Test Repository and **run by the QAVA Playwright runtime**. The
extension never replays tests.

It was built from the Stepwise recorder's capture logic (role and accessible
name detection, the element picker and highlight), with Stepwise's storage,
permission and playback model replaced. See "How it differs from Stepwise".

## Using it

1. In QAVA: **Automation Studio → Record & Create → Start recording**. Pick the
   environment (never PROD) and a name. QAVA shows a one-time **pairing code**.
2. Open the extension's side panel (toolbar icon). Enter the QAVA address and
   the code and choose **Connect**. Chrome asks once to allow the QAVA address.
3. Check the project, environment and approved hosts, then choose **Start
   recording in this tab**. Chrome asks to allow those hosts only. If the tab is
   not already on the environment, it opens the environment's URL.
4. Work through the process. Use **Add check → Shown / Text / Field value** and
   click an element to add a verification. **Pause** and **Resume** stop and
   restart capture.
5. Steps appear in the panel as QAVA will save them. **Edit** a step to change
   its description, action, typed value, expected value, match rule, the
   "changes business data" flag or its locators. Use ↑ ↓ to reorder and ✕ to
   remove.
6. **Stop & save to QAVA** creates the test (with its objects in the Object
   Repository). Open it in the Studio to add data, components and more checks,
   approve it and run it.

## Security model

| Area | Behaviour |
|---|---|
| Host access | No standing host permissions. `optional_host_permissions` are requested at the moment of use: the QAVA address on Connect, and the environment's approved hosts on Start. Capture scripts are registered only for those hosts and unregistered when the recording ends. Pages on other sites are never recorded. |
| Authentication | A one-time pairing code (shown in QAVA to a signed-in user with `author_automation` on that project) is exchanged for a token valid for that one recording only. The user's QAVA password is never entered in the extension. QAVA re-checks project access and the author permission on every call; if access is removed, the recording stops. |
| Token storage | `chrome.storage.session`: in memory only, never written to disk, set to trusted contexts so content scripts cannot read it. It is deleted when the recording is saved or disconnected. |
| Passwords and secrets | Redacted at capture in the page: password inputs, `autocomplete` password/one-time-code/card fields and fields whose name or label looks like a secret (password, PIN, token, API key, card number…) send no value. QAVA applies the same rule on receipt and stores the step as a reference to a project secret. "Field value" checks on sensitive fields are refused. |
| Captured data at rest | Events wait in an IndexedDB outbox, keyed by recording and sequence number, until QAVA confirms them, then they are deleted. The outbox never holds passwords. QAVA ignores a re-sent sequence number, so retrying after a network error cannot duplicate steps. |
| Page content | The panel sets all text with `textContent`; no server or page data is parsed as HTML. The extension pages use a strict CSP (`script-src 'self'`). |
| Playback | None. Running a test happens only in the QAVA runtime (QAVA runners or the customer-hosted agent), with its quality gates. |

### How it differs from Stepwise

| Stepwise | QAVA Recorder |
|---|---|
| `host_permissions: <all_urls>` and a content script on every page | Optional permissions for the environment's hosts, requested at Start |
| Steps (including typed passwords) in `chrome.storage.local` | No passwords captured; only a memory-only session token and a delivery outbox |
| Its own step format and HTML reports | QAVA's canonical format, computed by the QAVA server |
| Local playback with self-healing | No playback; healing is a reviewed suggestion in QAVA |

## Installing

### Developer / pilot (Load unpacked)

1. Chrome: open `chrome://extensions`. Edge: open `edge://extensions`.
2. Turn on **Developer mode**.
3. Choose **Load unpacked** and select this `extension/qava-recorder` folder.
4. Pin **QAVA Recorder** to the toolbar.

### Enterprise (managed devices)

Package and host the extension, then push it with policy. The extension asks
for host access at run time, so no additional host policy is needed, but IT may
restrict it further.

1. **Package**: on `chrome://extensions` choose **Pack extension** for this
   folder. Keep the generated `.pem` key safe; it fixes the extension ID across
   versions.
2. **Host** the `.crx` and an update manifest (`updates.xml`) on an internal
   HTTPS server, or publish it privately in the Chrome Web Store / Microsoft
   Edge Add-ons for your organisation.
3. **Force-install** with policy:
   - Chrome: `ExtensionInstallForcelist` = `<extension-id>;https://your-server/qava-recorder/updates.xml`
   - Edge: `ExtensionInstallForcelist` (Microsoft Edge policy) with the same value format.
   - Windows Group Policy: *Computer Configuration → Administrative Templates →
     Google Chrome (or Microsoft Edge) → Extensions → Configure the list of
     force-installed apps and extensions*.
4. **Optionally restrict** where it can ever run with `ExtensionSettings`
   `runtime_allowed_hosts` / `runtime_blocked_hosts` (for example allow only
   `*.oraclecloud.com` and your QAVA host). Chrome then refuses any other host
   even if a user approves it.

## Requirements and limitations

- Chrome or Edge 116 or later (Manifest V3 side panel).
- QAVA must be served over HTTPS, except `localhost` / `127.0.0.1` for local
  testing. Environments must be HTTPS (loopback allowed only when the QAVA
  server sets `STUDIO_ALLOW_LOOPBACK_HTTP=true`).
- **Add check** works in the top-level page. Clicks and typing inside frames are
  captured with their frame path, but the picker does not yet enter frames.
- Closed shadow DOM cannot be read by any extension. Open shadow roots are
  handled through `composedPath()`.
- Adapter steps that QAVA folds during normalisation (for example the Oracle
  Fusion list-of-values selection) can be reordered, removed and described in
  the panel. Their parameters are edited in the Studio's Flow Builder.
- No icon set is bundled yet; Chrome shows its default extension icon.
- Firefox is not supported (its side-panel and MV3 service-worker model differ).
  Tests recorded in Chrome or Edge run on any QAVA runner browser.

## Tests

`tests/test_automation_studio_recorder.py` covers the edit model, the token API
(redaction, edits, pause, save, revocation), and an end-to-end run. In that run
Chromium loads this extension unpacked, pairs it, records sign-in, navigation, a
Fusion-style list of values, a data-changing Submit and two checks on the local
fixture app, edits steps in the panel, saves, and the saved test passes on the
QAVA runtime. The test copy of the extension pre-grants `http://127.0.0.1/*`,
because automation cannot click Chrome's permission prompt. The shipped manifest
has no host permissions.
