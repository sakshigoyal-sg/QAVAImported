# Static review — client-side and cross-site (XSS, redirects, CSRF, CORS, framing, storage, SRI)

Scope: `static/portal.js`, `static/ui-kit.js`, `static/project-context.js`, `static/pages/*.js`,
`static/marketing/oracle-ai-site/event-26d-impact/app.js`, `app.py` middleware, `core/auth.py`,
`core/settings.py`. Branch `develop`, read-only; no repo files edited.
PoCs: `security-assessment/evidence/static-poc/client/`.
They run offline in headless Chromium with every network request aborted and the portal's own CSP
(`script-src 'self' 'unsafe-inline'`). No server, database or live system was touched.

Already tracked, so not repeated here: SEC-112 (`'unsafe-inline'` CSP), SEC-116 (download token not bound to a path), SEC-111 (video-bundle exemption).

---

## CS-01 — Copilot / Test-chat markdown renderer: link nesting breaks out of `href` (stored DOM XSS through LLM output)

- **Status:** CONFIRMED at the sink. The payload fires in the real `_cpRenderMarkdown` under the portal's CSP. The full cross-user path depends on the LLM repeating a URL, so that part is POTENTIAL (see below).
- **Where:** `static/portal.js:7727-7776` (`_cpRenderMarkdown`), specifically lines 7757-7762. Rendered via `innerHTML` at `portal.js:7292` (Copilot `_cpAppendAssistantMsg`) and `portal.js:7655` (Test-case chat `_tcAppendAssistantMsg`). Stored answers are replayed on session load at `portal.js:7090`.
- **Root cause:** the text is escaped first, which is correct. Two regexes then run in sequence:
  1. The markdown-link regex `\[([^\]]+)\]\((https?:\/\/[^)]+)\)` accepts **spaces** in the URL and emits `<a href="${url}">`.
  2. The plain-URL auto-linker `(^|[\s(])((https?:\/\/)[^\s<)"]+)` then runs on the resulting HTML. It matches a second `https://` that follows a space **inside the href attribute** and inserts a new `<a href="…">` there.

  The inserted `"` closes the outer `href`. The rest of the URL is then parsed as attributes, including an `on*` handler. No `"`, `<` or `)` is needed in the payload. `'` arrives as `&#39;`, which the browser decodes back to `'` inside an attribute.
- **Payload (as model output):** `[Oracle guide](https://a.example/ https://a.example/x/onmouseover=document.title='XSS';//)`
- **PoC:** `poc/client/extract_md.js` pulls `_cpEsc` and `_cpRenderMarkdown` verbatim from `portal.js` and renders the payload. `poc/client/run_md_poc.py` loads the output into Chromium with the portal CSP and hovers the link. Result: the `<a>` gains `onmouseover=document.title='XSS-FIRED';//"`, and the title changes to `XSS-FIRED`.
- **Who plants it, who it hits:** whoever can get the model to emit that string into an answer. Possible routes:
  - Indirect prompt injection through content the copilot retrieves: client documents or KB entries uploaded by any member of a shared project, or ingested release text.
  - The user's own prompt ("repeat this link exactly …"). This is self-XSS, but it becomes a social-engineering vector.

  It fires for the user who reads the answer, every time that session is reopened. The session token is in `sessionStorage['portal_token']` (`portal.js:49/126`), so script execution means session takeover (12 h token).
- **CVSS v3.1:** AV:N/AC:H/PR:L/UI:R/S:C/C:H/I:H/A:N = **7.5 (High)**. Use AC:H while the LLM step is unproven end to end.
- **CWE-79** (also CWE-116). **OWASP A03:2021 Injection.**
- **Fix:** Build anchors through the DOM, or run every replacement on escaped text and use one combined tokenizer:
  - Make the plain-URL pass skip text inside tags. Either split on `/<[^>]*>/` and only linkify the text segments, or run auto-linking **before** markdown links, using placeholders like the code-block ones.
  - Reject whitespace in markdown-link URLs (`[^)\s]+`).
  - Route every href through `safeHref()`.

  Better still, render with a vetted sanitizer (DOMPurify, vendored under `static/vendor`) after markdown conversion.
- **Regression test:** a node test (pattern of `tests/test_portal_ui_review.py`) that evaluates `_cpRenderMarkdown` on the payload above plus variants (nested `[https://…](https://…)`, two URLs in one link, URL inside a heading or list). Parse the output with a DOM and assert that no element has an attribute starting with `on` and that every `a[href]` is a single valid http(s) URL.

## CS-02 — Knowledge Base grid: LLM-produced `priority` interpolated raw into a `class="…"` attribute

- **Status:** CONFIRMED at the sink. The real `kbRenderList` was run in Chromium. The data path runs through LLM output, which is POTENTIAL.
- **Where:** `static/portal.js:4462`:
  `<span class="kb-action-priority kb-priority-${(a.priority||'').replace(/\s+/g,'-')}">`. Only whitespace is replaced; `"` passes through. The sibling at 4471 does escape `r.priority`, which shows the intended pattern.
- **Data path:**
  1. Impact-analysis model output `recommended_actions[].priority` (prompt schema `core/impact_analyzer.py:2601`; no enum enforcement found in `validation/validator.py`).
  2. Auto-saved to the KB (`core/knowledge_base.py:535`, project-scoped).
  3. Returned by `GET /kb/entries` (`knowledge_base.py:1046`).
  4. Rendered by `kbRenderList` for every user who can see that project's KB.

  An analyst who runs an impact analysis on a release-notes or text upload containing a prompt-injection instruction can plant it. It fires against other members of the project, and against privileged users, who see everything. The admin-only JSON import (`app.py:4541+`) is a second, privileged path.
- **PoC:** `poc/client/run_kb_poc.py` loads the real `portal.js` and calls `kbRenderList` with `priority = x"onmouseover="document.title='XSS-KB'`. The span gets a real `onmouseover` attribute, and hovering sets the title to `XSS-KB`. Spaces are not needed (`x"onmouseover=…` works as well).
- **CVSS v3.1:** AV:N/AC:H/PR:L/UI:R/S:C/C:H/I:H/A:N = **7.5 (High)**. Drops to Medium if the reviewers decide the LLM step is impractical.
- **CWE-79. OWASP A03:2021.**
- **Fix:** `kb-priority-${escapeHtml(String(a.priority||'').replace(/[^A-Za-z0-9_-]/g,'-'))}`. Also normalise `priority` server-side to the allowed set (`Immediate|Short-Term|Long-Term`, `P1|P2|P3`) before saving to the KB.
- **Regression test:** extend the node UI test to render `kbRenderList` with a quote-bearing priority and assert there is no `on*` attribute. A pytest that impact-result normalisation maps unknown priorities to a fixed value.

## CS-03 — Job-stat strings rendered without escaping (history card and new-guided-flow result)

- **Status:** POTENTIAL (mostly self-only today).
- **Where:**
  - `static/portal.js:3290`: `<span>${s.oracle_module || ''}</span>` (video-analysis `job.stats.oracle_module`, set from model output at `app.py:1524`).
  - `static/portal.js:5317`: `Module: <strong>${module}</strong>`, where `module = stats.module || stats.detected_module` (test-generation job result, partly from model detection over the uploaded document).
- **Who plants it, who it hits:** the content of an uploaded video or document, through the model's module detection. Today `/history` (`app.py:4313+`) returns only the caller's own jobs, so the victim is the uploader. This turns into cross-user XSS if jobs ever become project-visible, or if a customer's document is processed by a consultant.
- **CVSS v3.1:** AV:N/AC:H/PR:L/UI:R/S:U/C:L/I:L/A:N = **3.7 (Low)**.
- **CWE-79. OWASP A03:2021.**
- **Fix:** wrap both values in `escapeHtml()`.
- **Regression test:** a grep-style test, as below.

## CS-04 — Hand-quoted JS strings in inline handlers (rule deviation, not exploitable today)

- **Status:** WEAKNESS.
- **Where:**
  - `static/portal.js:9585`, `9625`, `9651`: `iaDetailInit('${jobId}')`. `jobId` is guarded by `/^[\w-]+$/` at `portal.js:9551`, so it is safe now.
  - `static/portal.js:7251`: `'${msgId}'`, an internal counter.
  - `static/portal.js:10589`: `'${color}18'`, a constant palette value.
- **Root cause:** these break the CLAUDE.md rule "always emit quotes via `jsArg`". Safety depends on a regex that sits about 70 lines away.
- **Fix:** use `iaDetailInit(${jsArg(jobId)})`.
- **Regression test:** a lint test that fails on `on\w+="[^"]*'\$\{` in `static/**/*.js`. Today it would flag exactly these three sites.
- **Scoring:** CWE-79 (hardening). OWASP A03. CVSS: n/a.

## CS-05 — Notification webhook URL persisted in un-scoped `localStorage`

- **Status:** WEAKNESS (Low).
- **Where:** `static/portal.js:4978-4991` writes `localStorage['notify_webhook']`. The key is not per user, and nothing found clears it on logout.
- **Impact:**
  - On a shared browser, the next user's test-generation and impact form is pre-filled with the previous user's webhook (often a secret-bearing Slack URL). The next user's job-completion notices (job type, short id, counts and risk, `app.py:746-775`) then go to the previous user's channel unless they notice the field.
  - The URL itself stays at rest in the browser.
- **CVSS v3.1:** AV:L/AC:H/PR:N/UI:R/S:U/C:L/I:N/A:N = **2.0 (Low)**.
- **CWE-922 / CWE-312. OWASP A04:2021 Insecure Design.**
- **Fix:** key the item by user id, as `project-context.js:65-85` already does, and clear it on logout. Alternatively, store the webhook server-side per project, encrypted like `webhook_sources`.
- **Regression test:** a node test that `logout()` removes the key and that the key includes the user id.

## CS-06 — Event booth keeps the visitor's work email in `sessionStorage` until a lead is submitted

- **Status:** INFORMATIONAL.
- **Where:** `static/marketing/oracle-ai-site/event-26d-impact/app.js:208-228`, key `evt26d.v2`.
- **Detail:** this is deliberate and documented. The email is cleared once the lead saves, and the session ends with the tab. It matters only if booth kiosks or shared devices are used. In that case, call `clearStore()` on an idle timeout.
- **Scoring:** CWE-359. OWASP A04. CVSS: n/a.

## CS-07 — CORS `allow_credentials=True` (benign today, footgun)

- **Status:** INFORMATIONAL.
- **Where:** `app.py:2446-2452` with `core/settings.py:243-248`. The default origins are `localhost:8000` and `127.0.0.1:8000`, and `.env` does not override them.
- **Detail:** no route authenticates by cookie (see "sound" below), so credentialed CORS grants nothing. However, if someone sets `ALLOWED_ORIGINS=*`, Starlette echoes the request Origin together with `Access-Control-Allow-Credentials: true`.
- **Fix:** set `allow_credentials=False`, since the SPA uses bearer headers only. Add a startup assertion that rejects `*`. Ops should set an explicit production origin list.
- **Scoring:** CWE-942. OWASP A05. CVSS: n/a.

---

## Checked and found sound

- **Escapers:**
  - `escapeHtml` and `jsArg` are correct for HTML body, attribute and JS-string-in-attribute contexts (`portal.js:1240-1254`).
  - `safeHref` (http/https only, escaped) at `portal.js:1321`; `safeExternalUrl` (https only) at `portal.js:1307`.
  - `ui-kit.js:28 esc`; `_cpEsc` at `portal.js:6972`; `studio.js:77 esc`; event-booth `esc` and `safeUrl` (`app.js:160-172`).
- **Toasts and dialogs:** `ui-kit.js:327-347` escapes the title, message and action label.
- **Copilot extras:** source chips and panel (`portal.js:7240-7277`) use `safeHref` and `_cpEsc`; suggestion pills use `jsArg`.
- **Impact detail:** drawer and citations (`impact-detail.js:928-942`, `1081`; `portal.js:2966-2982`, `5786-5800`, `9871-9884`).
- **Release Explorer:** tiles and bars (`release-explorer.js:209-263`) use `_rxEsc` and `jsArg`.
- **Studio:** migration preview (`studio.js:726-737`), builder summaries, schedule and run UI. Every string goes through `esc` or `jsArg`; ids are numeric.
- **Flow builder:** OTM list (`flow-builder.js:780-795`, `935-946`) uses `_fbEsc`, `_fbEscAttr` and `jsArg`. Status badges are enum-mapped server values.
- **Other pages:**
  - Config Studio chat lines (`config-studio.js:308`): text is escaped, links are numeric ids.
  - KB review queue (`portal.js:12696-12715`).
  - The other `kbRenderList` fields (`portal.js:4482-4520`; `providerKey` is stripped to `[a-z0-9_-]`).
  - FDD KV renderer (`portal.js:6440-6476`) and the process-map SVG (`portal.js:2085-2107`).
- **Inline handlers:** the roughly 80 single-line ones that interpolate without `jsArg` interpolate integer DB ids or constants only (list from grep, e.g. `studio.js:435-1649`, `config-studio.js:281-487`).
- **No dynamic code execution:** no `eval`, `new Function`, string `setTimeout` or `document.write` in first-party SPA code.
- **Client routing:** `_routeFromPath`/`_applyRoute` (`portal.js:838-880`) map the path only to an existing `page-*` element id. There are no `location=` / `window.open` sinks and no `next`/`redirect` parameters, and no `RedirectResponse` built from input in `app.py`/`core`. **No open redirect found.**
- **Event booth hash share link:** `parseSelectionHash` and `applySelection` (`app.js:272-285`, `233-243`) only accept values from the fixed INDUSTRIES / PILLARS / MODULES lists. Doc links go through `safeUrl` (https only) plus `esc`.
- **CSRF:** not applicable.
  - `core/auth.py:110-160`: the session JWT is accepted only from the `Authorization: Bearer` header. `?token=` accepts only download-scoped tokens, and only on GET (path binding is already SEC-116).
  - No `set_cookie` or `request.cookies` anywhere in `app.py`, `core/` or `fusion_test_studio/`.
  - `app.py:2596` reads `?token=` only to key rate limits and ignores download-scoped tokens.
- **Clickjacking:** `X-Frame-Options: DENY` and `frame-ancestors 'none'` on every response except the exact-prefix video bundles (SAMEORIGIN / `'self'`; `app.py:2455-2539`). `form-action` and `base-uri` are restricted, and `connect-src 'self'` limits where an XSS can exfiltrate to with fetch (a navigation-based leak is still possible).
- **Third-party loading:** the SPA, event booth and marketing pages load only Google Fonts CSS (CSP-pinned; SRI is not practical for dynamic Fonts CSS). The unpkg React/Babel URLs in `marketing/oracle-ai-site/assets/videos/*.html:374` are an inlined bundle manifest (uuid-mapped embedded payloads), not live fetches, and CSP `script-src` would block unpkg anyway. `static/vendor/flow-canvas` is self-hosted.
- **Browser storage:**
  - `sessionStorage['portal_token']` only, never `localStorage` (`portal.js:49/126`).
  - The project context is user-keyed (`project-context.js:65-85`).
  - Studio, feature-adoption and config-review `localStorage` entries hold UI state only.
