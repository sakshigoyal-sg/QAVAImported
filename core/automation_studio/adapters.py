"""Application adapters on top of the common model.

An adapter never forks the product. It contributes:

- ``preferred_attributes`` / ``excluded_attributes`` for locator building;
- an ``idle_script`` the driver polls after navigation and actions so playback
  waits for the application's own busy indicators;
- a default sign-in profile (field locators only, never credentials);
- adapter actions (``"<key>.<name>"``) that expand into core actions, so the
  engine stays application-neutral;
- a declared capability status. ``status`` is what QAVA can honestly claim:

  IMPLEMENTED_TESTED          exercised by automated tests against a real browser
  AWAITING_LIVE_VALIDATION    implemented, not yet run against the real application
  SEPARATE_RUNTIME            needs a non-browser runtime/connector (not in this build)
  NOT_SUPPORTED               not available

Adapter-specific locators in ``actions`` (e.g. Oracle Fusion's Navigator) are
written from Oracle's public UI conventions and are marked
AWAITING_LIVE_VALIDATION until the reliability pack runs on a real pod.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

IMPLEMENTED_TESTED = "IMPLEMENTED_TESTED"
AWAITING_LIVE_VALIDATION = "AWAITING_LIVE_VALIDATION"
SEPARATE_RUNTIME = "SEPARATE_RUNTIME"
NOT_SUPPORTED = "NOT_SUPPORTED"


def _c(strategy: str, value: str) -> dict:
    return {"strategy": strategy, "value": value}


def _step(action: str, target: Optional[dict] = None, value: Optional[dict] = None, **kw) -> dict:
    n = {"type": "step", "action": action}
    if target is not None:
        n["target"] = target
    if value is not None:
        n["value"] = value
    n.update(kw)
    return n


@dataclass
class AdapterAction:
    name: str
    label: str
    params: List[dict]                 # [{name, label, required, sensitive}]
    expand: Callable[[Dict[str, dict]], List[dict]]
    mutating: bool = False
    status: str = AWAITING_LIVE_VALIDATION
    description: str = ""


@dataclass
class Adapter:
    key: str
    name: str
    runtime: str                       # "playwright" | "sap_gui_scripting"
    status: str
    summary: str
    preferred_attributes: List[str] = field(default_factory=list)
    excluded_attributes: List[str] = field(default_factory=list)
    idle_script: str = "() => document.readyState === 'complete'"
    login_profile: Dict[str, dict] = field(default_factory=dict)
    actions: Dict[str, AdapterAction] = field(default_factory=dict)
    capabilities: Dict[str, str] = field(default_factory=dict)
    host_hints: List[str] = field(default_factory=list)

    def action_meta(self) -> Dict[str, dict]:
        return {f"{self.key}.{a.name}": {"needs_target": False, "takes_value": False, "is_assertion": False,
                                         "mutating": a.mutating, "label": a.label, "params": a.params,
                                         "status": a.status, "adapter": self.key}
                for a in self.actions.values()}

    def public(self) -> dict:
        return {"key": self.key, "name": self.name, "runtime": self.runtime, "status": self.status,
                "summary": self.summary, "capabilities": self.capabilities, "host_hints": self.host_hints,
                "login_profile": self.login_profile,
                "actions": [{"action": f"{self.key}.{a.name}", "label": a.label, "params": a.params,
                             "mutating": a.mutating, "status": a.status, "description": a.description}
                            for a in self.actions.values()]}


# ── Generic web ──────────────────────────────────────────────────────────────

GENERIC = Adapter(
    key="generic_web", name="Generic web application", runtime="playwright", status=IMPLEMENTED_TESTED,
    summary="Any browser application. Accessible-role, label and test-id locators; exactly-one-visible "
            "resolution; approved-host navigation.",
    login_profile={"username": {"candidates": [_c("label", "Username")]},
                   "password": {"candidates": [_c("label", "Password")]},
                   "submit": {"candidates": [_c("role", "button:Sign in")]}},
    capabilities={"record": IMPLEMENTED_TESTED, "playback": IMPLEMENTED_TESTED, "locators": IMPLEMENTED_TESTED,
                  "sign_in": IMPLEMENTED_TESTED, "cross_browser": IMPLEMENTED_TESTED},
)

# ── Oracle Fusion (Redwood / ADF) ────────────────────────────────────────────

_FUSION_IDLE = r"""() => {
  if (document.readyState !== 'complete') return false;
  for (const g of document.querySelectorAll('.AFBlockingGlassPane, .af_document_blocking-glass-pane')) {
    const st = getComputedStyle(g);
    if (st.display !== 'none' && st.visibility !== 'hidden' && g.getClientRects().length) return false;
  }
  if (document.querySelector('[aria-busy="true"]:not([hidden])')) return false;
  if (document.querySelector('oj-progress-circle:not([hidden]), .oj-progress-circle-indeterminate')) return false;
  return true;
}"""


def _fusion_select_lov(p: Dict[str, dict]) -> List[dict]:
    target = {"candidates": [_c("label", "{p:field}")], "description": "{p:field}"}
    option = {"candidates": [_c("role", "option:{p:value}"), _c("role", "gridcell:{p:value}"), _c("text", "{p:value}")],
              "description": "option {p:value}"}
    return [_step("fill", target, {"kind": "param", "name": "value"}, description="Type into {p:field}"),
            _step("wait_idle"),
            _step("click", option, description="Choose {p:value} from the list"),
            _step("wait_idle")]


def _fusion_open_task(p: Dict[str, dict]) -> List[dict]:
    out = [_step("click", {"candidates": [_c("role", "link:Navigator"), _c("role", "button:Navigator"),
                                          _c("attribute", "title=Navigator")], "description": "Navigator"}),
           _step("wait_idle"),
           _step("click", {"candidates": [_c("role", "link:{p:work_area}"), _c("text", "{p:work_area}")],
                           "description": "{p:work_area}"}), _step("wait_idle")]
    if p.get("task"):
        out += [_step("click", {"candidates": [_c("role", "link:{p:task}"), _c("text", "{p:task}")],
                                "description": "{p:task}"}), _step("wait_idle")]
    return out


def _fusion_verify_confirmation(p: Dict[str, dict]) -> List[dict]:
    dlg = {"candidates": [_c("role", "dialog:Confirmation"), _c("role", "alertdialog:Confirmation")],
           "description": "Confirmation message"}
    return [_step("wait_idle"), _step("assert_visible", dlg),
            _step("assert_text", dlg, {"kind": "param", "name": "text"}, match="contains")]


# ── Oracle asynchronous results: scheduled processes and integrations ────────
# These expand into the ordinary "wait until" loop (Call API → save the status →
# repeat) followed by a check, so they are plain steps of the same test.
# Endpoints come from Oracle's published REST documentation, never from memory:
#   - Financials REST "erpintegrations", finder ESSJobStatusRF;requestId=<id>,
#     response field RequestStatus (docs.oracle.com … farfa/op-erpintegrations-get.html)
#   - Oracle Integration 3 "Retrieve an Integration Instance",
#     /ic/api/integration/v1/monitoring/instances/{id}?integrationInstance=<name>
#     (docs.oracle.com … application-integration/rest-api/…-monitoring-instances-id-get.html)
# Both are AWAITING_LIVE_VALIDATION: not yet run against a real pod. The status
# path and the finished / successful values are editable in the step for that reason.

def _txt(spec: Optional[dict], default: str = "") -> str:
    """A step parameter as text usable inside an API field (``${name}`` for a variable)."""
    if not spec:
        return default
    if spec.get("kind") == "variable":
        return "${" + str(spec.get("name") or "") + "}"
    if spec.get("kind") == "secret":
        return "${secret:" + str(spec.get("name") or "") + "}"
    v = str(spec.get("value", "") if spec.get("kind") == "literal" else "")
    return v if v != "" else default


def _num(spec: Optional[dict], default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(int(float(_txt(spec, str(default)))), hi))
    except ValueError:
        return default


def _csv(spec: Optional[dict], default: str) -> List[str]:
    return [x.strip() for x in _txt(spec, default).split(",") if x.strip()]


def _wait_for_status(request: dict, status_path: str, variable: str, good: List[str], bad: List[str],
                     interval: int, timeout: int, what: str) -> List[dict]:
    loop = {"type": "loop", "mode": "until", "interval_seconds": interval, "timeout_seconds": timeout,
            "description": f"Wait until {what} finishes",
            "condition": {"kind": "variable_in", "variable": variable, "values": good + bad},
            "children": [_step("api_request", params=request, description=f"Ask for the status of {what}"),
                         _step("extract_response", variable=variable,
                               params={"source": "json", "path": status_path, "default": ""},
                               description=f"Read the status of {what}")]}
    check = _step("assert_variable", value={"kind": "literal", "value": "^(" + "|".join(good) + ")$"}, match="regex",
                  variable=variable, description=f"Verify {what} finished successfully")
    return [loop, check]


def _fusion_wait_scheduled_process(p: Dict[str, dict]) -> List[dict]:
    request = {"connection": _txt(p.get("connection")), "method": "GET",
               "path": "/erpintegrations?finder=ESSJobStatusRF;requestId=" + _txt(p.get("request_id")),
               "body_type": "none"}
    return _wait_for_status(request, _txt(p.get("status_path"), "items[0].RequestStatus"),
                            _txt(p.get("save_status_as"), "process_status"),
                            _csv(p.get("success_statuses"), "SUCCEEDED"),
                            _csv(p.get("failure_statuses"), "ERROR,WARNING,CANCELLED,EXPIRED"),
                            _num(p.get("interval_seconds"), 15, 1, 600), _num(p.get("timeout_seconds"), 900, 1, 21600),
                            "the scheduled process")


def _oic_wait_integration(p: Dict[str, dict]) -> List[dict]:
    path = "/ic/api/integration/v1/monitoring/instances/" + _txt(p.get("instance_id"))
    service = _txt(p.get("integration_instance"))
    if service:
        path += "?integrationInstance=" + service
    request = {"connection": _txt(p.get("connection")), "method": "GET", "path": path, "body_type": "none"}
    return _wait_for_status(request, _txt(p.get("status_path"), "status"),
                            _txt(p.get("save_status_as"), "integration_status"),
                            _csv(p.get("success_statuses"), "COMPLETED"),
                            _csv(p.get("failure_statuses"), "FAILED,ABORTED"),
                            _num(p.get("interval_seconds"), 10, 1, 600), _num(p.get("timeout_seconds"), 600, 1, 21600),
                            "the integration")


_WAIT_PARAMS = [{"name": "status_path", "label": "Status path in the response (optional)", "required": False},
                {"name": "success_statuses", "label": "Successful statuses, comma separated (optional)", "required": False},
                {"name": "failure_statuses", "label": "Failed statuses, comma separated (optional)", "required": False},
                {"name": "interval_seconds", "label": "Check every (seconds, optional)", "required": False},
                {"name": "timeout_seconds", "label": "Give up after (seconds, optional)", "required": False},
                {"name": "save_status_as", "label": "Keep the status in variable (optional)", "required": False}]


FUSION = Adapter(
    key="oracle_fusion", name="Oracle Fusion Cloud (Redwood / ADF)", runtime="playwright",
    status=AWAITING_LIVE_VALIDATION,
    summary="Redwood and ADF aware: data-oj-subid locators, generated ADF ids rejected, row-anchored table "
            "cells, waits for ADF glass pane / busy indicators, list-of-values folding.",
    preferred_attributes=["data-oj-subid", "data-afr-fid"],
    excluded_attributes=[],
    idle_script=_FUSION_IDLE,
    login_profile={"username": {"candidates": [_c("label", "User ID"), _c("attribute", "id=userid")]},
                   "password": {"candidates": [_c("label", "Password"), _c("attribute", "id=password")]},
                   "submit": {"candidates": [_c("role", "button:Sign In"), _c("attribute", "id=btnActive")]}},
    actions={
        "select_lov": AdapterAction("select_lov", "Select from list of values",
                                    [{"name": "field", "label": "Field label", "required": True},
                                     {"name": "value", "label": "Value", "required": True}],
                                    _fusion_select_lov, description="Type into an LOV / combobox and choose the matching option."),
        "open_task": AdapterAction("open_task", "Open work area task (Navigator)",
                                   [{"name": "work_area", "label": "Work area", "required": True},
                                    {"name": "task", "label": "Task", "required": False}],
                                   _fusion_open_task, description="Navigator → work area → task."),
        "verify_confirmation": AdapterAction("verify_confirmation", "Verify confirmation message",
                                             [{"name": "text", "label": "Message contains", "required": True}],
                                             _fusion_verify_confirmation),
        "wait_for_scheduled_process": AdapterAction(
            "wait_for_scheduled_process", "Wait for scheduled process (ESS)",
            [{"name": "connection", "label": "API connection (Oracle Fusion REST)", "required": True},
             {"name": "request_id", "label": "Process (request) ID", "required": True}] + _WAIT_PARAMS,
            _fusion_wait_scheduled_process,
            description="Polls the process status through the Fusion REST API until it finishes, then checks it "
                        "succeeded. The connection address must end at the REST version, for example "
                        "…/fscmRestApi/resources/11.13.18.05."),
        "wait_for_integration": AdapterAction(
            "wait_for_integration", "Wait for integration instance (OIC)",
            [{"name": "connection", "label": "API connection (Oracle Integration)", "required": True},
             {"name": "instance_id", "label": "Integration instance ID", "required": True},
             {"name": "integration_instance", "label": "Service instance name (Oracle Integration 3)", "required": False}]
            + _WAIT_PARAMS,
            _oic_wait_integration,
            description="Polls an Oracle Integration instance through the monitoring REST API until it finishes, "
                        "then checks it completed."),
    },
    capabilities={"record": IMPLEMENTED_TESTED, "playback": AWAITING_LIVE_VALIDATION,
                  "locators": IMPLEMENTED_TESTED, "sign_in": AWAITING_LIVE_VALIDATION,
                  "idle_wait": AWAITING_LIVE_VALIDATION, "lov": AWAITING_LIVE_VALIDATION,
                  "cross_browser": AWAITING_LIVE_VALIDATION, "api_steps": IMPLEMENTED_TESTED,
                  "multi_window": IMPLEMENTED_TESTED, "scheduled_process_wait": AWAITING_LIVE_VALIDATION,
                  "integration_wait": AWAITING_LIVE_VALIDATION},
    host_hints=["*.oraclecloud.com"],
)

# ── Salesforce Lightning ─────────────────────────────────────────────────────

def _sf_open_app(p: Dict[str, dict]) -> List[dict]:
    return [_step("click", {"candidates": [_c("role", "button:App Launcher")], "description": "App Launcher"}),
            _step("fill", {"candidates": [_c("placeholder", "Search apps and items..."),
                                          _c("role", "combobox:Search apps and items...")],
                           "description": "App Launcher search"}, {"kind": "param", "name": "app"}),
            _step("click", {"candidates": [_c("role", "option:{p:app}"), _c("text", "{p:app}")], "description": "{p:app}"}),
            _step("wait_idle")]


SALESFORCE = Adapter(
    key="salesforce", name="Salesforce Lightning", runtime="playwright", status=AWAITING_LIVE_VALIDATION,
    summary="Lightning-aware: excludes per-render data-aura ids, waits for SLDS spinners, App Launcher action.",
    preferred_attributes=["data-target-selection-name", "data-field-id"],
    excluded_attributes=["data-aura-rendered-by", "data-aura-class"],
    idle_script="() => document.readyState === 'complete' && !document.querySelector('.slds-spinner_container:not(.slds-hide)')",
    login_profile={"username": {"candidates": [_c("label", "Username"), _c("attribute", "id=username")]},
                   "password": {"candidates": [_c("label", "Password"), _c("attribute", "id=password")]},
                   "submit": {"candidates": [_c("attribute", "id=Login"), _c("role", "button:Log In")]}},
    actions={"open_app": AdapterAction("open_app", "Open app (App Launcher)",
                                       [{"name": "app", "label": "App or item", "required": True}], _sf_open_app)},
    capabilities={"record": IMPLEMENTED_TESTED, "playback": AWAITING_LIVE_VALIDATION, "sign_in": AWAITING_LIVE_VALIDATION},
    host_hints=["*.lightning.force.com", "*.my.salesforce.com"],
)

# ── ServiceNow ───────────────────────────────────────────────────────────────

def _sn_open_module(p: Dict[str, dict]) -> List[dict]:
    return [_step("fill", {"candidates": [_c("placeholder", "Filter"), _c("label", "Enter search term to filter All menu")],
                           "description": "Navigator filter"}, {"kind": "param", "name": "module"}),
            _step("click", {"candidates": [_c("role", "link:{p:module}"), _c("text", "{p:module}")], "description": "{p:module}"}),
            _step("wait_idle")]


SERVICENOW = Adapter(
    key="servicenow", name="ServiceNow", runtime="playwright", status=AWAITING_LIVE_VALIDATION,
    summary="Next Experience aware: shadow-DOM piercing locators via Playwright, gsft_main frame, navigator filter.",
    preferred_attributes=["data-id", "aria-controls"],
    idle_script="() => document.readyState === 'complete' && !document.querySelector('.loading-indicator:not([hidden])')",
    login_profile={"username": {"candidates": [_c("attribute", "id=user_name"), _c("label", "User name")]},
                   "password": {"candidates": [_c("attribute", "id=user_password"), _c("label", "Password")]},
                   "submit": {"candidates": [_c("attribute", "id=sysverb_login"), _c("role", "button:Log in")]}},
    actions={"open_module": AdapterAction("open_module", "Open module (navigator)",
                                          [{"name": "module", "label": "Module name", "required": True}], _sn_open_module)},
    capabilities={"record": IMPLEMENTED_TESTED, "playback": AWAITING_LIVE_VALIDATION, "sign_in": AWAITING_LIVE_VALIDATION},
    host_hints=["*.service-now.com"],
)

# ── SAP Fiori (web) and SAP GUI (native) ─────────────────────────────────────

def _fiori_open_tile(p: Dict[str, dict]) -> List[dict]:
    return [_step("click", {"candidates": [_c("role", "link:{p:tile}"), _c("text", "{p:tile}")],
                            "description": "Tile {p:tile}"}), _step("wait_idle")]


SAP_FIORI = Adapter(
    key="sap_fiori", name="SAP Fiori (web)", runtime="playwright", status=AWAITING_LIVE_VALIDATION,
    summary="UI5-aware: stable control ids preferred over generated __xmlview ids, waits for the UI5 busy indicator.",
    preferred_attributes=["data-sap-ui"],
    idle_script=("() => document.readyState === 'complete' && !document.querySelector('.sapUiLocalBusyIndicator, "
                 ".sapMBusyIndicator') && !(window.sap && sap.ui && sap.ui.getCore && sap.ui.getCore().getUIDirty && "
                 "sap.ui.getCore().getUIDirty())"),
    login_profile={"username": {"candidates": [_c("label", "User"), _c("attribute", "id=USERNAME_FIELD-inner")]},
                   "password": {"candidates": [_c("label", "Password"), _c("attribute", "id=PASSWORD_FIELD-inner")]},
                   "submit": {"candidates": [_c("role", "button:Log On")]}},
    actions={"open_tile": AdapterAction("open_tile", "Open launchpad tile",
                                        [{"name": "tile", "label": "Tile title", "required": True}], _fiori_open_tile)},
    capabilities={"record": IMPLEMENTED_TESTED, "playback": AWAITING_LIVE_VALIDATION},
)

SAP_GUI = Adapter(
    key="sap_gui", name="SAP GUI for Windows (native)", runtime="sap_gui_scripting", status=SEPARATE_RUNTIME,
    summary="Native SAP GUI cannot be driven by a browser engine. Needs the SAP GUI Scripting API on a Windows "
            "agent with scripting enabled by the SAP basis team. Model, editor and reporting are shared; the "
            "runtime connector is not part of this build.",
    capabilities={"record": SEPARATE_RUNTIME, "playback": SEPARATE_RUNTIME},
)

ADAPTERS: Dict[str, Adapter] = {a.key: a for a in (GENERIC, FUSION, SALESFORCE, SERVICENOW, SAP_FIORI, SAP_GUI)}


def get(key: Optional[str]) -> Adapter:
    return ADAPTERS.get(key or "generic_web", GENERIC)


def all_action_meta() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    for a in ADAPTERS.values():
        out.update(a.action_meta())
    return out


def expand_action(node: dict) -> Optional[List[dict]]:
    """Expand an adapter action step into core steps; None if not an adapter action."""
    action = node.get("action", "")
    if "." not in action:
        return None
    key, name = action.split(".", 1)
    ad = ADAPTERS.get(key)
    if not ad or name not in ad.actions:
        raise ValueError(f"unknown adapter action {action}")
    act = ad.actions[name]
    params = copy.deepcopy(node.get("params") or {})
    for p in act.params:
        if p.get("required") and not params.get(p["name"]):
            raise ValueError(f"{act.label}: '{p['label']}' is required")
    steps = act.expand(params)
    for i, s in enumerate(steps):
        s["id"] = f"{node.get('id', 'x')}.{i + 1}"
        s["bind"] = params          # engine resolves {p:name} tokens and {"kind": "param"} values from these
        if act.mutating:
            s["mutating"] = True
    return steps
