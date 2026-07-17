"""
Agent Mesh Protocol — message schema for inter-agent communication.

AgentMessage is the universal envelope. Agents send capabilities and
receive results via this schema. The mesh broker (AgentMesh) routes messages
by capability, not by agent name, enabling dynamic agent replacement.
"""
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class AgentCapability(str, Enum):
    # Data capabilities
    HEALTH_CHECK      = "health_check"
    FETCH_ACTIVITY    = "fetch_activity"
    # Quality capabilities
    EVALUATE_JOB      = "evaluate_job"
    SCORE_KB          = "score_kb"
    APPROVE_KB        = "approve_kb"
    # Knowledge capabilities
    INGEST_DOCS       = "ingest_docs"
    ENRICH_KB         = "enrich_kb"
    TRAVERSE_GRAPH    = "traverse_graph"
    # Report capabilities
    GENERATE_REPORT   = "generate_report"
    BUILD_SCENARIO    = "build_scenario"
    # Oracle intelligence
    COMPARE_RELEASES  = "compare_releases"
    PREDICT_REGRESSION = "predict_regression"
    COMPUTE_READINESS = "compute_readiness"
    # Orchestration
    PLAN_GOAL         = "plan_goal"
    VALIDATE_RESULT   = "validate_result"


@dataclass
class AgentMessage:
    capability:     AgentCapability
    payload:        Any                         # input data
    from_agent:     str = ""
    to_agent:       str = ""                    # "" = broadcast to any capable agent
    message_id:     str = field(default_factory=lambda: str(uuid.uuid4())[:12])
    correlation_id: str = ""                    # for request-reply matching
    created_at:     float = field(default_factory=time.time)
    result:         Any = None                  # filled by the handling agent
    error:          Optional[str] = None
    status:         str = "pending"             # pending | processing | done | error

    def reply(self, result: Any = None, error: Optional[str] = None) -> "AgentMessage":
        return AgentMessage(
            capability=self.capability,
            payload=self.payload,
            from_agent=self.to_agent,
            to_agent=self.from_agent,
            message_id=str(uuid.uuid4())[:12],
            correlation_id=self.message_id,
            result=result,
            error=error,
            status="done" if error is None else "error",
        )
