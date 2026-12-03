# 18 — Unified workflow model: schema reference

> **As built:** the field names and limits finally implemented are recorded in
> [`20-unified-automation-as-built.md`](20-unified-automation-as-built.md). Where the two differ, that file wins.

**Date:** 2026-11-15.

**Branch:** `studio-unified-automation`.

**Status:** planned. This is the reference the phases build to. Section 1 says what exists today;
everything after it is planned and is marked so. When a phase lands, its section is updated to
"built" with the commit.

**Rule:** the schema stays `qava.flow/1`. Every change is additive. A definition saved before this
work validates and runs exactly as it did.

---

## 1. What exists today (unchanged)

- Top level: `{schema, application, parameters, nodes}` (`core/automation_studio/model.py:1-52`).
- Node types: `step`, `group`, `if`, `loop`, `component`, `try`, `comment`.
- A step: `action`, `target`, `value`, `match`, `timeout_seconds`, `mutating`, `variable`,
  `continue_on_failure`, `description`, `params`.
- Value kinds: `literal`, `variable`, `secret`, `generated`.
- One engine (`engine.py`) walks the tree with one variable scope per data row and asks one driver
  to perform one action at a time.

## 2. One model, one execution context (planned)

UI steps, window steps, API steps and wait steps are entries in the same `ACTIONS` table, live in
the same node tree, are stored in the same test repository, and run in the same engine walk with
the same scope. There is no second engine and no separate API test store. A value extracted from
an API response is an ordinary variable; a later UI step can type it.

## 3. New actions (planned)

### 3.1 Windows

| Action | Value | Meaning |
|---|---|---|
| `wait_for_window` | alias to give the new window | Waits for the page opened by the preceding step and names it. Optional `params.url_contains` / `params.title_contains`. |
| `switch_window` | alias | Makes that window the current one. `main` is always the first page. |
| `close_window` | alias (default: current) | Closes it and returns to `main`. |

Aliases are `main`, then `window_2`, `window_3` in opening order, or a name the tester gives.
The recorder writes these steps itself: `wait_for_window` when a tab joins the session, and
`switch_window` whenever two consecutive events come from different tabs.

### 3.2 API request

`api_request` takes no target. Its settings are in `params`:

| Field | Meaning |
|---|---|
| `connection` | Name of a connection defined on the environment (section 5). Required. |
| `method` | `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `HEAD`, `OPTIONS`. |
| `path` | Path appended to the connection's base URL. `${var}` allowed. |
| `query` | Object of name → value. `${var}` allowed. |
| `headers` | Object of name → value. A value may be `{"kind":"secret","name":...}`. |
| `body_type` | `none`, `json`, `xml`, `soap`, `form`, `text`. |
| `body` | Text. `${var}` allowed. For `soap` this is the envelope template. |
| `soap_action` | Sent as the `SOAPAction` header when `body_type` is `soap`. |
| `save_as` | Name to keep the response under. Default `last`. |

The step passes when a response is received. It does not judge the status code; that is the job
of `assert_response`. A network failure or a refused host fails or blocks the step.

### 3.3 Checking and extracting a response

`assert_response` is an assertion. It counts toward the rule that a run cannot pass without a
passing check.

| Field | Meaning |
|---|---|
| `params.response` | Which saved response. Default `last`. |
| `params.source` | `status`, `header`, `json`, `xml`, `body`, `duration_ms`. |
| `params.path` | Header name, JSON path (`items[0].Status`), or XPath subset for XML. |
| `match` | `equals`, `contains`, `regex`, plus `less_than` / `greater_than` for numbers. |
| `value` | The expected value. |

`extract_response` has the same `response`, `source` and `path`, and writes the result to
`variable`.

### 3.4 Waiting for something to finish

A new loop mode, `until`:

| Field | Meaning |
|---|---|
| `mode` | `until` |
| `condition` | Any condition kind (section 4). Evaluated after each pass over the children. |
| `interval_seconds` | Pause between passes. Default 10. |
| `timeout_seconds` | Give up after this long. Capped by `STUDIO_POLL_MAX_SECONDS` (default 1800). |
| `children` | Ordinary steps. Usually an `api_request` and an `extract_response`. |

The loop ends as soon as the condition is true. On timeout the node fails with "condition not met
after N seconds". The existing 200-iteration cap still applies. Cancel and the project-access
check run before every step inside the loop, as they do everywhere.

### 3.5 Oracle helpers

Two adapter actions, each expanding into the steps above:
`oracle_fusion.wait_for_scheduled_process` and `oic.wait_for_integration_instance`.

They ship labelled **NOT VERIFIED**. Their endpoint paths are taken from Oracle's published REST
documentation when Phase 4 is built, and are confirmed only by a run against a real pod.

## 4. New condition kinds (planned)

Added to the existing `variable_equals`, `variable_not_empty`, `element_visible`, `element_absent`:

| Kind | Fields |
|---|---|
| `variable_matches` | `variable`, `pattern` (regular expression) |
| `variable_in` | `variable`, `values` (list) |
| `response_status_is` | `response` (default `last`), `status` (number or list) |

`if` and `until` both accept all seven.

## 5. Connections (planned)

A connection is a named API endpoint on a Studio environment. Table `studio_connections`:

| Column | Meaning |
|---|---|
| `environment_id`, `name` | Unique together. Steps refer to the name. |
| `kind` | `rest`, `soap`, `fusion_rest`, `oic`. A label; it selects defaults, not a different engine. |
| `base_url` | Validated with the same rule as an environment's base URL. |
| `auth_type` | `none`, `basic`, `bearer`, `api_key`, `oauth_client_credentials`. |
| `username` | For `basic`. |
| `secret_name` | A **reference** into the existing `studio_secrets`. The secret is never copied. |
| `token_url`, `scopes` | For `oauth_client_credentials`. |
| `api_key_header` | For `api_key`. |
| `default_headers_json` | Sent with every request. |

A step can only call a host that belongs to its connection. On the QAVA-hosted runner the call goes
through the pinned-address check used by every other outbound request, and redirects are not
followed. The customer-hosted agent is exempt from the private-network block, exactly as its
browser already is.

## 6. Execution rules (planned)

**Where API steps run.** In the engine, not the browser driver. They work the same on the hosted
worker and on the customer agent, and a test with no browser step at all is valid.

**Templating.** `${var}` works in every API field and in condition values, as well as in literal
values where it works today.

**Taint.** A value that came from a secret stays secret. This holds through `${}` and through
`set_variable`. A token fetched by one step is masked in every later record that uses it.

**Mutating.** `GET`, `HEAD` and `OPTIONS` are not mutating. Every other method is mutating by
default: never retried, not recovered by a `try` block, not skipped by `continue_on_failure`, and
shown to the approver. A reviewer can mark a read-only `POST` (a search) as not mutating; the
override is visible in review.

**Environment tier.** PROD stays refused by preflight. Second-person approval is unchanged.

**Failure wording.** Two categories join the existing set: "API returned an error status" and
"integration did not complete in time".

## 7. Evidence (planned)

`studio_run_steps` gains one nullable column, `detail_json`.

- Window steps: `{"window": "window_2"}`.
- UI steps on a window other than `main`: the same field.
- API steps: `{"request": {method, url, headers, body_excerpt}, "response": {status, duration_ms,
  headers, body_excerpt, size}}`.

Rules: `Authorization`, cookie and API-key headers are masked. Secret values are masked wherever
they appear. Body excerpts are capped. The existing text scrubber is applied. Nothing binary is
stored.

## 8. Recording edits (planned)

The edit document gains `inserted`: a list of `{after: "r<seq>", node: {...}}`. The node is an
ordinary step, checked by the same validator. This is how a tester puts an API request between two
recorded UI actions before saving.

Events gain `tab` (the session alias). An event with no `tab` is treated as `main`, so an older
extension keeps working against a newer server.

## 9. Compatibility (planned)

- **Old definitions:** unchanged. No field is renamed or removed.
- **Old runners:** the runner reports a capability version when it claims a run. If a test needs a
  newer one, preflight answers BLOCKED: "this runner needs an update to run API or multi-window
  steps". Nothing fails halfway.
- **Old extension, new server:** works; everything is `main`.
- **New extension, old session:** works; unknown fields are ignored by `normalize()`.
- **Unknown action in the editor:** shown with a warning border instead of a silent dot.

## 10. Worked examples

### (a) Recorded UI steps, an inserted API request, a value reused across two windows

```json
{
  "schema": "qava.flow/1",
  "application": "oracle_fusion",
  "parameters": [{"name": "supplier", "default": "Acme Supplies"}],
  "nodes": [
    {"id": "n1", "type": "step", "action": "sign_in"},
    {"id": "n2", "type": "step", "action": "click",
     "target": {"candidates": [{"strategy": "role", "value": "button:Create Requisition"}]}},
    {"id": "n3", "type": "step", "action": "fill",
     "target": {"candidates": [{"strategy": "label", "value": "Supplier"}]},
     "value": {"kind": "variable", "name": "supplier"}},
    {"id": "n4", "type": "step", "action": "click", "mutating": true,
     "target": {"candidates": [{"strategy": "role", "value": "button:Submit"}]}},
    {"id": "n5", "type": "step", "action": "extract_text", "variable": "req_number",
     "target": {"candidates": [{"strategy": "test_id", "value": "confirmation-number"}]}},

    {"id": "n6", "type": "step", "action": "api_request",
     "description": "Read the requisition back through the API",
     "params": {"connection": "procurement_api", "method": "GET",
                "path": "/requisitions", "query": {"q": "Requisition=${req_number}"},
                "save_as": "req"}},
    {"id": "n7", "type": "step", "action": "assert_response",
     "params": {"response": "req", "source": "status"},
     "match": "equals", "value": {"kind": "literal", "value": "200"}},
    {"id": "n8", "type": "step", "action": "extract_response", "variable": "req_header_id",
     "params": {"response": "req", "source": "json", "path": "items[0].HeaderId"}},

    {"id": "n9", "type": "step", "action": "click",
     "target": {"candidates": [{"strategy": "role", "value": "link:Open approval history"}]}},
    {"id": "n10", "type": "step", "action": "wait_for_window",
     "value": {"kind": "literal", "value": "approvals"}},
    {"id": "n11", "type": "step", "action": "fill",
     "target": {"candidates": [{"strategy": "label", "value": "Search"}]},
     "value": {"kind": "variable", "name": "req_header_id"}},
    {"id": "n12", "type": "step", "action": "assert_text",
     "target": {"candidates": [{"strategy": "row_cell", "value": "Status"}]},
     "match": "contains", "value": {"kind": "literal", "value": "Pending"}},
    {"id": "n13", "type": "step", "action": "close_window",
     "value": {"kind": "literal", "value": "approvals"}},
    {"id": "n14", "type": "step", "action": "switch_window",
     "value": {"kind": "literal", "value": "main"}}
  ]
}
```

Steps n6–n8 were inserted in the recorder panel between two recorded actions. The path and field
names are placeholders for the example, not Oracle endpoints.

### (b) Submit in the UI, then wait until an API reports completion

```json
{
  "schema": "qava.flow/1",
  "application": "oracle_fusion",
  "parameters": [],
  "nodes": [
    {"id": "n1", "type": "step", "action": "sign_in"},
    {"id": "n2", "type": "step", "action": "click", "mutating": true,
     "target": {"candidates": [{"strategy": "role", "value": "button:Submit"}]}},
    {"id": "n3", "type": "step", "action": "extract_text", "variable": "process_id",
     "target": {"candidates": [{"strategy": "test_id", "value": "process-id"}]}},

    {"id": "n4", "type": "loop", "mode": "until",
     "description": "Wait until the process completes",
     "interval_seconds": 15, "timeout_seconds": 900,
     "condition": {"kind": "variable_in", "variable": "process_status",
                   "values": ["SUCCEEDED", "ERROR", "WARNING"]},
     "children": [
       {"id": "n5", "type": "step", "action": "api_request",
        "params": {"connection": "process_api", "method": "GET",
                   "path": "/processes/${process_id}", "save_as": "proc"}},
       {"id": "n6", "type": "step", "action": "extract_response", "variable": "process_status",
        "params": {"response": "proc", "source": "json", "path": "Status"}}
     ]},

    {"id": "n7", "type": "step", "action": "assert_variable", "variable": "process_status",
     "match": "equals", "value": {"kind": "literal", "value": "SUCCEEDED"}}
  ]
}
```

The loop stops on any final state, and the check after it decides pass or fail. A process that
ends in error fails the test at once instead of waiting for the timeout.
