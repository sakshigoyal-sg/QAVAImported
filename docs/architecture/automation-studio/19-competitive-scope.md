# 19 — Competitive scope: tabs, API steps and integration testing

**Date:** 2026-11-15.

**Branch:** `studio-unified-automation`.

**Scope:** what Opkey, Panaya and Winfo say in their **own** documentation and product pages about
five capabilities, compared with what QAVA has today and what the approved plan adds.

**Method and limits.**
- Sources are the vendors' own sites only, found by web search on 2026-11-15. Search summaries were
  read; most pages were not opened in full, and one Opkey page refused direct retrieval (HTTP 403).
- Vendor pages are marketing or help text. A claim here means "the vendor says so", not "verified
  in the product". Nothing was tested in a trial.
- Where nothing official was found, the cell reads **not confirmed from official sources**. That
  is not a statement that the capability is absent.

---

## 1. Summary table

| Capability | Opkey | Panaya | Winfo (WinfoTest) | QAVA today | QAVA planned |
|---|---|---|---|---|---|
| Multi-tab / multi-window in a test | Window keywords documented (`SelectWindow`, `SetFocusOnWindow`); a blog post says the recorder follows multiple tabs and windows | ScriptBuilder web instructions can target a tab by automatic detection, title or number | not confirmed from official sources | No. One tab recorded, one page played back | Yes (Phase 2) |
| API testing (REST / SOAP) | Documented: Service Repository with REST and SOAP services, authentication, methods | Documented: an "API Call" instruction in ScriptBuilder | not confirmed from official sources | No | Yes, REST and SOAP (Phase 3) |
| UI + API in one test | not confirmed from official sources (function libraries pass outputs between steps; mixing services with UI keywords is not stated in what was found) | Stated: the API Call instruction runs during a script and captures response values as script parameters | not confirmed from official sources | No | Yes, one model, one variable scope (Phases 1 and 3) |
| Integration / asynchronous monitoring | Marketing says FBDI, BIP, REST/SOAP calls and ESS job chains need validating after an update; how a test waits for one is not confirmed from official sources | not confirmed from official sources | Marketing lists "integrations with third-party systems" in upgrade validation; mechanism not confirmed from official sources | No | Yes, a bounded "wait until" loop (Phase 4); Oracle helpers ship NOT VERIFIED until run on a pod |
| Oracle-specific content | Oracle Cloud update testing is a headline offering; describes itself as an Oracle partner | Oracle testing pages; an Oracle EBS recorder option that does not cover Oracle Cloud screens, with a browser-extension route for Cloud | Positioned on Oracle Cloud quarterly updates and Redwood; "AI Script Assistant" recorder; self-healing | Fusion adapter (LOV folding, login profile), release-impact → regression lineage | Unchanged, plus two Oracle wait helpers |

---

## 2. Opkey

- **API testing.** The help site documents adding a REST service to a Service Repository: enter
  the service address, choose an authentication type, add methods and parameters
  ([Adding Rest Service](https://www.opkey.com/help/adding-rest-service),
  [Creating REST API Method in Opkey](https://customerhub.opkey.com/support/solutions/articles/88000030637-creating-rest-api-method-in-opkey)).
  The knowledge base lists a companion "Adding Soap Service" article
  ([Opkey Knowledge Base](https://www.opkey.com/opkey-knowledge-base)).
- **Windows.** The keyword reference documents `SelectWindow` (select a child window by title) and
  `SetFocusOnWindow` (focus by index, 0 = parent)
  ([Generic Keywords](https://www.opkey.com/Help/docs/opkey-help/opkey-keyword-documentation/generic-keywords/)).
  A blog post says the engine and recorder handle multiple tabs and windows
  ([How to Handle Popup Windows With Opkey?](https://www.opkey.com/blog/how-to-handle-popup-windows-with-opkey));
  the page could not be opened directly, so this rests on the search summary.
- **Recorder.** A support article describes the web recorder and its record-and-playback view
  ([Opkey recorder and its features](https://customerhub.opkey.com/support/solutions/articles/88000030688-opkey-recorder-and-it-s-features)).
  Whether the recorder writes window-switch steps automatically is not confirmed from official sources.
- **UI + API in one test.** Function libraries let one step's output feed another
  ([Creating Function Library by adding test steps](https://www.opkey.com/Help/docs/opkey-help/working-with-function-libraries/creating-function-library-by-adding-test-steps/)).
  A page that states service calls and UI keywords run in the same test was not found: not
  confirmed from official sources.
- **Integration.** Opkey's Oracle update page says inbound files, outbound extracts, web-service
  calls and scheduled-job chains must work after every update
  ([Stress-free Oracle Cloud Updates](https://www.opkey.com/oracle-cloud-updates)). How a test
  waits for or monitors one is not confirmed from official sources.

## 3. Panaya

- **Tabs.** Product updates describe choosing which browser tab a web instruction targets:
  automatic, by title, or by number
  ([Test Automation Product Updates](https://success.panaya.com/docs/test-automation-product-updates)).
- **API.** ScriptBuilder has an "API Call" instruction for calling an API during a script,
  checking a backend service and capturing response values as script parameters
  ([ScriptBuilder API Call Instruction](https://success.panaya.com/docs/scriptbuilder-api-calls-instruction),
  [Script Builder Instruction Types](https://success.panaya.com/docs/script-builder-instruction-types)).
  Supported authentication methods and SOAP support are not confirmed from official sources.
- **Recorder and execution.** Scripts are recorded with ScriptBuilder and run by an Automation
  Agent; a browser extension is involved
  ([Test Automation Setup](https://success.panaya.com/docs/panaya-test-automation-setup-guide),
  [Codeless Test Automation](https://www.panaya.com/test-automation/)).
- **Oracle.** The manual-test recorder has an Oracle EBS option that does not support Oracle Cloud
  screens; Cloud recording goes through the browser route
  ([Run & Document Oracle Tests](https://success.panaya.com/docs/how-to-run-document-oracle-tests),
  [Risk-Based Oracle Testing](https://www.panaya.com/testing/oracle-testing/)).
- **Integration / asynchronous waits.** Not confirmed from official sources.

## 4. Winfo (WinfoTest)

- **Recorder.** Winfo describes an "AI Script Assistant" that records navigation and identifies
  elements by visible labels, and says it is tuned for Redwood
  ([WinfoTest overview](https://winfosolutions.com/blogs/winfotest-the-ultimate-ai-powered-automation-tool-for-oracle-cloud-applications/),
  [Redwood UI](https://winfosolutions.com/blogs/why-traditional-test-automation-fails-for-redwood-ui-and-how-winfotest-fixes-it/)).
- **Self-healing.** Described in
  [Self-Healing Test Automation](https://winfosolutions.com/blogs/self-healing-test-automation-how-winfotest-minimizes-maintenance-with-ai/).
- **Multi-tab, API steps, UI + API, asynchronous monitoring.** Not confirmed from official sources.
  Winfo's pages mention validating third-party integrations in general terms only
  ([Oracle Cloud testing challenges](https://winfosolutions.com/blogs/top-6-testing-challenges-for-oracle-cloud-applications/)).
- No product documentation site was found; everything above is blog material.

---

## 5. What QAVA's planned scope matches, and what it does not

**Matches after the plan**
- Following a popup or a second tab in record and playback (Opkey and Panaya both document some
  form of this).
- REST and SOAP calls as test steps (Opkey documents both; Panaya documents an API call).
- Passing an API response value into a later step (Panaya states this; Opkey's function libraries
  pass outputs between steps).

**Where the plan aims to be clearer than what the vendors document**
- An API request is inserted between recorded UI actions, in the recorder itself, and shares one
  variable scope with them.
- A bounded "wait until" step with a stated timeout and a fail-fast final-state check. None of the
  three vendors' pages found describe this.
- A passing run updates the project's real integration record.
- Data-changing API calls are marked, never retried, and shown to a second-person approver.

**Does not match, by choice or not yet**
- Load and performance testing (Opkey markets it): out of scope.
- A library of pre-built Oracle test content (Opkey markets one): QAVA has its own generated
  library and release-impact lineage, not a vendor pack.
- Desktop-application steps (Panaya documents limited Windows support): out of scope.
- Recording across tabs is not built yet; today QAVA is behind Opkey and Panaya here.
- Oracle scheduled-process and OIC waits will ship unverified until a real pod is available.

**Caution for anyone quoting this.** Do not present "not confirmed" cells as competitor gaps.
Confirm against a trial or the vendor before using any row in sales material.
