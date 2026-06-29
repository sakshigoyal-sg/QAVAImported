"""
MeshAgent — abstract base for all agents in the mesh.

Each agent declares its CAPABILITIES and implements handle().
The mesh broker routes inbound messages to matching agents.
Agents can send messages to peers via self._mesh.send().

All platform services (KnowledgeGraph, EvaluationEngine, ModelRouter,
PromptStore, Telemetry, audit_log) are available as properties.
"""
import logging
from abc import ABC, abstractmethod
from typing import List, Optional, TYPE_CHECKING

from agent.mesh.protocol import AgentCapability, AgentMessage

if TYPE_CHECKING:
    from agent.mesh.mesh import AgentMesh

logger = logging.getLogger(__name__)


class MeshAgent(ABC):
    """
    Abstract base. Subclass and implement:
      - NAME: str
      - CAPABILITIES: List[AgentCapability]
      - handle(message) -> AgentMessage
    """
    NAME: str = "base_agent"
    CAPABILITIES: List[AgentCapability] = []

    def __init__(self, mesh: Optional["AgentMesh"] = None):
        self._mesh   = mesh
        self._logger = logging.getLogger(f"agent.mesh.{self.NAME}")

    def supports(self, capability: AgentCapability) -> bool:
        return capability in self.CAPABILITIES

    @abstractmethod
    def handle(self, message: AgentMessage) -> AgentMessage:
        """Process a message. Return a reply message."""
        ...

    def send(self, capability: AgentCapability, payload, to_agent: str = "") -> Optional[AgentMessage]:
        """Send a message to any agent with the given capability."""
        if self._mesh is None:
            self._logger.warning("send() called without mesh — no-op")
            return None
        msg = AgentMessage(
            capability=capability,
            payload=payload,
            from_agent=self.NAME,
            to_agent=to_agent,
        )
        return self._mesh.dispatch(msg)

    # ── Shared service properties ──────────────────────────────────────────────

    @property
    def kg(self):
        from core.knowledge_graph import KnowledgeGraph
        return KnowledgeGraph()

    @property
    def evaluation(self):
        from core.evaluation import EvaluationEngine
        return EvaluationEngine()

    @property
    def prompts(self):
        from core.prompt_store import PromptStore
        return PromptStore()

    @property
    def router(self):
        from core.model_router import ModelRouter
        return ModelRouter()

    def audit(self, event, user_id=0, resource_id="", metadata=None):
        try:
            from core.audit import audit_log
            audit_log(event, user_id=user_id, resource_id=resource_id, metadata=metadata or {})
        except Exception:
            pass
