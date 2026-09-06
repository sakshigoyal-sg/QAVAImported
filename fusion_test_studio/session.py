"""Append-only in-memory recording session used by the TM-0 feasibility layer."""

from dataclasses import dataclass, field
from typing import List

from .contracts import ContractError, RecordingEvent


@dataclass
class RecordingSession:
    session_id: str
    project_ref: str
    allowed_host: str
    state: str = "CREATED"
    _events: List[RecordingEvent] = field(default_factory=list)

    def start(self) -> None:
        if self.state != "CREATED":
            raise ContractError("only a new recording can be started")
        self.state = "RECORDING"

    def pause(self) -> None:
        if self.state != "RECORDING":
            raise ContractError("only an active recording can be paused")
        self.state = "PAUSED"

    def resume(self) -> None:
        if self.state != "PAUSED":
            raise ContractError("only a paused recording can be resumed")
        self.state = "RECORDING"

    def append(self, event: RecordingEvent) -> None:
        if self.state != "RECORDING":
            raise ContractError("events can only be appended while recording")
        event.validate()
        if event.session_id != self.session_id:
            raise ContractError("event belongs to another session")
        if self._events and event.sequence <= self._events[-1].sequence:
            raise ContractError("recording event sequence must be strictly increasing")
        if any(item.event_id == event.event_id for item in self._events):
            raise ContractError("duplicate event id")
        if len(self._events) >= 5000:
            raise ContractError("recording event limit reached; finish and review this flow")
        self._events.append(event)

    def finish(self) -> List[RecordingEvent]:
        if self.state not in {"RECORDING", "PAUSED"}:
            raise ContractError("recording cannot be finished from its current state")
        self.state = "FINISHED"
        return list(self._events)

    @property
    def events(self) -> List[RecordingEvent]:
        return list(self._events)
