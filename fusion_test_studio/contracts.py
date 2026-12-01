"""Versioned contracts shared by recorder, reviewer, playback, and export."""

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from . import SCHEMA_VERSION


ALLOWED_ACTIONS = {
    "NAVIGATE",
    "CLICK",
    "ENTER_TEXT",
    "SELECT_VALUE",
    "SELECT_ROW",
    "UPLOAD_FILE",
    "WAIT_FOR",
    "ASSERT_VALUE",
    "ASSERT_VISIBLE",
    "EXTRACT_VALUE",
    "SUBMIT",
    "APPROVE",
    "REJECT",
    "DELETE",
    "CANCEL",
    "DRAG_AND_DROP",
    "MULTI_SELECT",
}
SENSITIVE_ACTIONS = {"SUBMIT", "APPROVE", "REJECT", "DELETE", "CANCEL"}
VALUE_CLASSES = {
    "NONE",
    "CONSTANT",
    "VARIABLE",
    "GENERATED",
    "EXTRACTED",
    "ENVIRONMENT_VALUE",
    "SECRET_REFERENCE",
    "SENSITIVE_REDACTED",
}
# A named, generous bound (no real Fusion flow approaches this) -- fails
# closed against a pathological/oversized payload the same way every other
# bound in this module already works, rather than leaving flow.steps
# entirely unbounded.
MAX_STEPS_PER_FLOW = 500


class ContractError(ValueError):
    pass


FRAME_PATH_RE = re.compile(r"^[0-9]+(?:/[0-9]+)*$")

# Only a stable, attribute-based row key is ever captured -- never a
# text-derived one. Row text (e.g. a customer name in the first cell) is
# exactly the kind of thing that legitimately differs between recording and
# playback (different seed data, different environment), so a text-keyed row
# candidate would be actively misleading rather than merely low-stability.
# Fails closed instead: no row_context is captured at all when none of these
# attributes exist on the row ancestor.
ROW_CONTEXT_ATTRIBUTE_KEYS = {"data-oj-subid", "data-testid", "data-test-id", "data-automation-id", "id"}


def _validate_row_context(row_context: Optional[Dict[str, Any]]) -> None:
    if row_context is None:
        return
    if set(row_context.keys()) != {"attribute", "value", "cell_index"}:
        raise ContractError("invalid row context")
    attribute, value, cell_index = row_context["attribute"], row_context["value"], row_context["cell_index"]
    if attribute not in ROW_CONTEXT_ATTRIBUTE_KEYS:
        raise ContractError("invalid row context attribute")
    if not isinstance(value, str) or not value or len(value) > 300:
        raise ContractError("invalid row context value")
    if isinstance(cell_index, bool) or not isinstance(cell_index, int) or not 0 <= cell_index < 200:
        raise ContractError("invalid row context cell index")


def _validate_frame_path(frame_path: str) -> None:
    if frame_path and (len(frame_path) > 200 or not FRAME_PATH_RE.match(frame_path)):
        raise ContractError("invalid frame path")


@dataclass(frozen=True)
class LocatorCandidate:
    strategy: str
    value: str
    stability: float
    uniqueness: float
    readability: float
    reason: str
    match_count: Optional[int] = None
    frame_path: str = ""

    def validate(self) -> None:
        if self.strategy not in {
            "role",
            "label",
            "test_id",
            "attribute",
            "relative",
            "text",
            "css",
            "xpath",
            "row_cell",
        }:
            raise ContractError("unsupported locator strategy")
        if not self.value or len(self.value) > 2000:
            raise ContractError("invalid locator value")
        for score in (self.stability, self.uniqueness, self.readability):
            if isinstance(score, bool) or not 0 <= score <= 1:
                raise ContractError("locator scores must be between 0 and 1")
        _validate_frame_path(self.frame_path)


@dataclass(frozen=True)
class ValueBinding:
    classification: str = "NONE"
    reference: Optional[str] = None
    value: Optional[str] = None

    def validate(self) -> None:
        if self.classification not in VALUE_CLASSES:
            raise ContractError("unknown value classification")
        if (
            self.classification in {"SECRET_REFERENCE", "VARIABLE", "GENERATED", "EXTRACTED", "ENVIRONMENT_VALUE"}
            and not self.reference
        ):
            raise ContractError("classified value requires a reference")
        if self.classification in {"SECRET_REFERENCE", "SENSITIVE_REDACTED"} and self.value is not None:
            raise ContractError("secret or sensitive values cannot be persisted")


BOUNDING_BOX_KEYS = {"x", "y", "width", "height", "viewport_width", "viewport_height"}


@dataclass(frozen=True)
class RecordingEvent:
    event_id: str
    session_id: str
    sequence: int
    event_type: str
    page_title: str
    url_pattern: str
    ui_profile: str
    element_role: str = ""
    element_name: str = ""
    element_label: str = ""
    attributes: Dict[str, str] = field(default_factory=dict)
    value_binding: ValueBinding = field(default_factory=ValueBinding)
    screenshot_ref: Optional[str] = None
    frame_path: str = ""
    ancestor_context: List[str] = field(default_factory=list)
    bounding_box: Optional[Dict[str, float]] = None
    row_context: Optional[Dict[str, Any]] = None
    # DRAG_AND_DROP only -- the drop-target element, captured symmetrically
    # to the element_role/element_name/element_label/attributes quartet
    # above (which for a DRAG_AND_DROP event describes the drag SOURCE).
    # Every other event type must leave these empty -- validated below --
    # so this is purely additive for every pre-existing event type.
    target_role: str = ""
    target_name: str = ""
    target_label: str = ""
    target_attributes: Dict[str, str] = field(default_factory=dict)

    def validate(self) -> None:
        if not self.event_id or not self.session_id or self.sequence < 0:
            raise ContractError("invalid event identity")
        if self.event_type not in ALLOWED_ACTIONS | {"FOCUS", "BLUR", "MOUSE_MOVE", "SCROLL"}:
            raise ContractError("unsupported event type")
        if self.ui_profile not in {"REDWOOD", "CLASSIC", "AUTO"}:
            raise ContractError("unsupported UI profile")
        self.value_binding.validate()
        _validate_frame_path(self.frame_path)
        if len(self.ancestor_context) > 3 or any(
            not isinstance(item, str) or len(item) > 200 for item in self.ancestor_context
        ):
            raise ContractError("invalid ancestor context")
        if self.bounding_box is not None:
            if set(self.bounding_box.keys()) - BOUNDING_BOX_KEYS:
                raise ContractError("invalid bounding box fields")
            for key, value in self.bounding_box.items():
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not -100000 <= value <= 100000:
                    raise ContractError("invalid bounding box value")
        _validate_row_context(self.row_context)
        has_target = bool(self.target_role or self.target_name or self.target_label or self.target_attributes)
        if self.event_type == "DRAG_AND_DROP":
            if not self.target_role or not self.target_attributes:
                raise ContractError("DRAG_AND_DROP requires a captured drop target")
        elif has_target:
            raise ContractError("target_* fields are only valid on a DRAG_AND_DROP event")


@dataclass(frozen=True)
class SemanticStep:
    step_id: str
    sequence: int
    action: str
    business_description: str
    object_key: str
    locator_candidates: List[LocatorCandidate]
    value_binding: ValueBinding = field(default_factory=ValueBinding)
    expected: Optional[Dict[str, Any]] = None
    timeout_seconds: int = 30
    review_required: bool = True
    confidence: float = 0.0
    source_event_ids: List[str] = field(default_factory=list)
    frame_path: str = ""
    page_url: str = ""
    ancestor_context: List[str] = field(default_factory=list)
    row_context: Optional[Dict[str, Any]] = None
    # DRAG_AND_DROP only -- the drop-target's own ranked locator candidates.
    # locator_candidates (above) continues to mean the drag SOURCE for this
    # action, unchanged in meaning for every other action.
    target_locator_candidates: List[LocatorCandidate] = field(default_factory=list)
    # MULTI_SELECT only -- one locator-candidate bundle per selected element
    # AFTER the first (the first element's candidates live in
    # locator_candidates, so the existing "interactive steps require
    # locator_candidates" check below already covers it for free).
    additional_targets: List[List[LocatorCandidate]] = field(default_factory=list)

    def validate(self) -> None:
        if self.action not in ALLOWED_ACTIONS:
            raise ContractError("invalid semantic action")
        if not self.step_id or self.sequence < 1 or not self.business_description:
            raise ContractError("invalid semantic step")
        if isinstance(self.confidence, bool) or not 0 <= self.confidence <= 1:
            raise ContractError("invalid step confidence")
        if not 1 <= self.timeout_seconds <= 300:
            raise ContractError("invalid timeout")
        if self.action not in {"NAVIGATE", "WAIT_FOR"} and not self.locator_candidates:
            raise ContractError("interactive steps require locator candidates")
        for locator in self.locator_candidates:
            locator.validate()
        self.value_binding.validate()
        _validate_frame_path(self.frame_path)
        if len(self.page_url) > 1000:
            raise ContractError("invalid page url")
        if len(self.ancestor_context) > 3 or any(
            not isinstance(item, str) or len(item) > 200 for item in self.ancestor_context
        ):
            raise ContractError("invalid ancestor context")
        _validate_row_context(self.row_context)
        if self.action == "DRAG_AND_DROP":
            if not self.target_locator_candidates:
                raise ContractError("DRAG_AND_DROP requires target locator candidates")
            if self.additional_targets:
                raise ContractError("DRAG_AND_DROP does not use additional_targets")
        elif self.action == "MULTI_SELECT":
            if not self.additional_targets:
                raise ContractError("MULTI_SELECT requires at least one additional target")
            if self.target_locator_candidates:
                raise ContractError("MULTI_SELECT does not use target_locator_candidates")
        elif self.target_locator_candidates or self.additional_targets:
            raise ContractError(
                "target_locator_candidates/additional_targets are only valid for DRAG_AND_DROP/MULTI_SELECT"
            )
        for locator in self.target_locator_candidates:
            locator.validate()
        for bundle in self.additional_targets:
            if not bundle:
                raise ContractError("additional_targets entries must be non-empty")
            for locator in bundle:
                locator.validate()


@dataclass(frozen=True)
class FlowDefinition:
    flow_id: str
    name: str
    version: int
    project_ref: str
    pillar: str
    module: str
    business_process: str
    ui_profile: str
    steps: List[SemanticStep]
    tags: List[str] = field(default_factory=list)

    def validate(self) -> None:
        if not self.flow_id or not self.name or self.version < 1 or not self.project_ref:
            raise ContractError("invalid flow identity")
        if not self.steps:
            raise ContractError("flow must contain at least one step")
        if len(self.steps) > MAX_STEPS_PER_FLOW:
            raise ContractError(f"flow exceeds the maximum of {MAX_STEPS_PER_FLOW} steps")
        sequences = [step.sequence for step in self.steps]
        if sequences != list(range(1, len(self.steps) + 1)):
            raise ContractError("step sequence must be contiguous")
        if len(set(self.tags)) != len(self.tags):
            raise ContractError("tags must be unique")
        for step in self.steps:
            step.validate()

    def to_dict(self) -> Dict[str, Any]:
        self.validate()
        return asdict(self)


def contract_envelope(kind: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "kind": kind, "payload": payload}


def flow_from_dict(payload: Dict[str, Any]) -> FlowDefinition:
    """Strictly rebuild a flow received from the Studio editor."""
    steps = []
    for raw in payload.get("steps", []):
        binding = ValueBinding(**(raw.get("value_binding") or {}))
        locators = [LocatorCandidate(**item) for item in raw.get("locator_candidates", [])]
        target_locators = [LocatorCandidate(**item) for item in raw.get("target_locator_candidates", [])]
        additional_targets = [
            [LocatorCandidate(**item) for item in bundle] for bundle in raw.get("additional_targets", [])
        ]
        expected = raw.get("expected")
        if raw.get("action") == "NAVIGATE" and not (expected or {}).get("url"):
            legacy_url = re.search(r"https://[^\s]+", str(raw.get("business_description", "")))
            if legacy_url:
                expected = {"url": legacy_url.group(0)}
        steps.append(
            SemanticStep(
                step_id=raw["step_id"],
                sequence=raw["sequence"],
                action=raw["action"],
                business_description=raw["business_description"],
                object_key=raw["object_key"],
                locator_candidates=locators,
                value_binding=binding,
                expected=expected,
                timeout_seconds=raw.get("timeout_seconds", 30),
                review_required=raw.get("review_required", True),
                confidence=raw.get("confidence", 0.0),
                source_event_ids=list(raw.get("source_event_ids", [])),
                frame_path=raw.get("frame_path", ""),
                page_url=raw.get("page_url", ""),
                ancestor_context=list(raw.get("ancestor_context", [])),
                row_context=raw.get("row_context"),
                target_locator_candidates=target_locators,
                additional_targets=additional_targets,
            )
        )
    flow = FlowDefinition(
        flow_id=payload["flow_id"],
        name=payload["name"],
        version=payload["version"],
        project_ref=payload["project_ref"],
        pillar=payload["pillar"],
        module=payload["module"],
        business_process=payload["business_process"],
        ui_profile=payload["ui_profile"],
        steps=steps,
        tags=list(payload.get("tags", [])),
    )
    flow.validate()
    return flow


@dataclass(frozen=True)
class TestCaseDefinition:
    test_case_id: str
    title: str
    project_ref: str
    test_type: str
    pillar: str
    module: str
    business_process: str
    priority: str
    risk: str
    tags: List[str]
    automation_flow_ref: Optional[str] = None
    requirement_refs: List[str] = field(default_factory=list)
    release_refs: List[str] = field(default_factory=list)

    def validate(self) -> None:
        if not self.test_case_id or not self.title or not self.project_ref:
            raise ContractError("invalid test-case identity")
        if self.test_type not in {"MANUAL", "AUTOMATED", "HYBRID"}:
            raise ContractError("invalid test type")
        if self.priority not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
            raise ContractError("invalid priority")
        if self.risk not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
            raise ContractError("invalid risk")
        if len(set(self.tags)) != len(self.tags) or any(not tag.strip() or len(tag) > 100 for tag in self.tags):
            raise ContractError("tags must be unique, non-empty, and bounded")


@dataclass(frozen=True)
class TestSuiteDefinition:
    suite_id: str
    name: str
    project_ref: str
    test_case_refs: List[str]
    tags: List[str] = field(default_factory=list)

    def validate(self) -> None:
        if not self.suite_id or not self.name or not self.project_ref:
            raise ContractError("invalid suite identity")
        if not self.test_case_refs or len(set(self.test_case_refs)) != len(self.test_case_refs):
            raise ContractError("suite requires unique test-case references")


@dataclass(frozen=True)
class TestPlanDefinition:
    plan_id: str
    name: str
    project_ref: str
    oracle_release: str
    environment_ref: str
    suite_refs: List[str]
    selected_test_case_refs: List[str] = field(default_factory=list)
    entry_criteria: List[str] = field(default_factory=list)
    exit_criteria: List[str] = field(default_factory=list)
    evidence_policy: str = "STANDARD"

    def validate(self) -> None:
        if not self.plan_id or not self.name or not self.project_ref or not self.environment_ref:
            raise ContractError("invalid plan identity")
        if not self.suite_refs and not self.selected_test_case_refs:
            raise ContractError("plan requires at least one suite or selected test case")
        if len(set(self.suite_refs)) != len(self.suite_refs) or len(set(self.selected_test_case_refs)) != len(
            self.selected_test_case_refs
        ):
            raise ContractError("plan references must be unique")
        if self.evidence_policy not in {"STANDARD", "RELEASE_SIGN_OFF", "REGULATED"}:
            raise ContractError("invalid evidence policy")


@dataclass(frozen=True)
class PublishedReportManifest:
    report_id: str
    report_type: str
    project_ref: str
    plan_ref: str
    run_refs: List[str]
    scope_hash: str
    content_hash: str
    published_at: str
    approved_by_ref: str
    known_limitations: List[str] = field(default_factory=list)

    def validate(self) -> None:
        if not all(
            (
                self.report_id,
                self.report_type,
                self.project_ref,
                self.plan_ref,
                self.scope_hash,
                self.content_hash,
                self.published_at,
                self.approved_by_ref,
            )
        ):
            raise ContractError("published report manifest is incomplete")
        if not self.run_refs:
            raise ContractError("published report requires execution lineage")
