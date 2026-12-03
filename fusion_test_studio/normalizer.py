"""Convert immutable browser events into reviewable semantic steps."""

from typing import List

from .contracts import RecordingEvent, SemanticStep, SENSITIVE_ACTIONS
from .locators import build_locator_candidates, locator_score


NOISE_EVENTS = {"FOCUS", "BLUR", "MOUSE_MOVE", "SCROLL"}
ACTION_DESCRIPTIONS = {
    "NAVIGATE": "Navigate to {target}",
    "CLICK": "Select {target}",
    "ENTER_TEXT": "Enter a value in {target}",
    "SELECT_VALUE": "Select a value for {target}",
    "SELECT_ROW": "Select the required row in {target}",
    "UPLOAD_FILE": "Upload the required file using {target}",
    "WAIT_FOR": "Wait for {target}",
    "ASSERT_VALUE": "Verify the value of {target}",
    "ASSERT_VISIBLE": "Verify {target} is displayed",
    "EXTRACT_VALUE": "Capture the value from {target}",
    "SUBMIT": "Submit using {target}",
    "APPROVE": "Approve using {target}",
    "REJECT": "Reject using {target}",
    "DELETE": "Delete using {target}",
    "CANCEL": "Cancel using {target}",
    "DRAG_AND_DROP": "Drag {target} to {drop_target}",
    # MULTI_SELECT is never produced by normalize_events (see below -- it's
    # synthesized post-hoc by manager.py from a run of CLICK steps), but an
    # entry is kept here anyway since ACTION_DESCRIPTIONS is indexed with no
    # default -- an omission here would raise KeyError the moment anything
    # ever normalizes one, so this is cheap insurance, not dead code.
    "MULTI_SELECT": "Select the required rows starting with {target}",
}


def normalize_events(events: List[RecordingEvent]) -> List[SemanticStep]:
    steps: List[SemanticStep] = []
    for event in sorted(events, key=lambda item: item.sequence):
        event.validate()
        if event.event_type in NOISE_EVENTS:
            continue
        if (
            event.event_type == "NAVIGATE"
            and steps
            and steps[-1].action == "NAVIGATE"
            and (steps[-1].expected or {}).get("url") == event.url_pattern
        ):
            continue
        target = event.element_label or event.element_name or event.page_title or "the page"
        locators = build_locator_candidates(
            event.element_role,
            event.element_name,
            event.element_label,
            event.attributes,
            page_url=event.url_pattern,
            row_context=event.row_context,
        )
        confidence = locator_score(locators[0]) if locators else (0.95 if event.event_type == "NAVIGATE" else 0.45)
        target_locators: List = []
        description_kwargs = {"target": target}
        if event.event_type == "DRAG_AND_DROP":
            drop_target = event.target_label or event.target_name or "the target location"
            target_locators = build_locator_candidates(
                event.target_role,
                event.target_name,
                event.target_label,
                event.target_attributes,
                page_url=event.url_pattern,
            )
            # A drag is only as trustworthy as its weaker-scored end -- this
            # naturally pushes review_required true (below) when the drop
            # target scored low even though the source scored well, rather
            # than only ever judging the source's own confidence.
            confidence = min(confidence, locator_score(target_locators[0]) if target_locators else 0.45)
            description_kwargs["drop_target"] = drop_target
        steps.append(
            SemanticStep(
                step_id=f"step_{len(steps) + 1:03d}",
                sequence=len(steps) + 1,
                action=event.event_type,
                business_description=ACTION_DESCRIPTIONS[event.event_type].format(**description_kwargs),
                object_key=_object_key(event),
                locator_candidates=locators,
                value_binding=event.value_binding,
                expected={"url": event.url_pattern} if event.event_type == "NAVIGATE" else None,
                review_required=event.event_type in SENSITIVE_ACTIONS or confidence < 0.85,
                confidence=confidence,
                source_event_ids=[event.event_id],
                frame_path=event.frame_path,
                page_url=event.url_pattern,
                ancestor_context=event.ancestor_context,
                row_context=event.row_context,
                target_locator_candidates=target_locators,
            )
        )
    return steps


def _object_key(event: RecordingEvent) -> str:
    base = event.element_label or event.element_name or event.element_role or "page"
    safe = "_".join(base.casefold().split())
    return f"{event.ui_profile.casefold()}.{safe}"[:160]
