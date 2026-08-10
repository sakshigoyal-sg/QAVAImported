"""
The controlled executable-step representation (Phase 4, Track B).

A generated test case's free-text steps (core/test_generator.py's
`action`/`navigation_path`/`ui_element`/`expected_result` fields — LLM prose,
not machine-executable) are never run directly. A human must map them into
this small, fixed action vocabulary and approve the result
(POST .../approve-automation → executable_test_definitions table) before
anything may execute. This module is that vocabulary's only definition —
no other file may invent a new action name.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional

# The entire action vocabulary. Deliberately small and closed — no
# "run_script"/"eval"/free-form action exists, so nothing downstream of an
# approved ExecutableTest can execute arbitrary instructions.
ACTIONS = frozenset({
    "navigate", "click", "fill", "select", "search",
    "wait_for", "assert_visible", "assert_text", "assert_value", "capture",
})


class InvalidActionError(ValueError):
    pass


@dataclass
class ExecutableStep:
    step_no: int
    action: str
    target: str                       # a selector/locator descriptor, adapter-interpreted
    value: str = ""                   # fill/select value, or expected text for asserts
    expected: str = ""                # human-readable expected outcome, for evidence display

    def __post_init__(self):
        if self.action not in ACTIONS:
            raise InvalidActionError(
                f"step {self.step_no}: action '{self.action}' is not in the "
                f"approved vocabulary {sorted(ACTIONS)}"
            )

    def to_dict(self) -> dict:
        return {"step_no": self.step_no, "action": self.action, "target": self.target,
                "value": self.value, "expected": self.expected}

    @staticmethod
    def from_dict(d: dict) -> "ExecutableStep":
        return ExecutableStep(step_no=d["step_no"], action=d["action"], target=d.get("target", ""),
                               value=d.get("value", ""), expected=d.get("expected", ""))


@dataclass
class ExecutableTest:
    tc_entity_id: str
    steps: List[ExecutableStep] = field(default_factory=list)
    environment_binding: str = ""

    def to_dict(self) -> dict:
        return {"tc_entity_id": self.tc_entity_id, "environment_binding": self.environment_binding,
                "steps": [s.to_dict() for s in self.steps]}

    @staticmethod
    def from_dict(d: dict) -> "ExecutableTest":
        return ExecutableTest(
            tc_entity_id=d["tc_entity_id"],
            environment_binding=d.get("environment_binding", ""),
            steps=[ExecutableStep.from_dict(s) for s in d.get("steps", [])],
        )


def validate_steps(raw_steps: List[dict]) -> List[ExecutableStep]:
    """Raises InvalidActionError on the first step outside the vocabulary —
    used by the approve-automation route before ANY row is written, so a
    partially-invalid approval never lands in executable_test_definitions."""
    return [ExecutableStep.from_dict(s) for s in raw_steps]
