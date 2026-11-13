"""
AgentMesh — the message broker and agent registry.

Agents register their capabilities at startup. The mesh routes each inbound
AgentMessage to the first capable registered agent (or a specified agent by name).

Designed for single-process use (no network transport). For distributed mesh,
replace dispatch() with a Redis pub/sub or message queue implementation.

Usage:
    from agent.mesh.mesh import AgentMesh
    from agent.mesh.release_intelligence_agent import ReleaseIntelligenceAgent
    from agent.mesh.quality_mesh_agent import QualityMeshAgent

    mesh = AgentMesh()
    mesh.register(ReleaseIntelligenceAgent(mesh))
    mesh.register(QualityMeshAgent(mesh))

    msg = AgentMessage(
        capability=AgentCapability.COMPUTE_READINESS,
        payload={"impact_result": {...}, "release": "26B"},
        from_agent="orchestrator",
    )
    reply = mesh.dispatch(msg)
    print(reply.result)     # ReadinessReport dict
"""
import contextvars
import logging
import time
from typing import Dict, List, Optional

from agent.mesh.protocol import AgentCapability, AgentMessage
from agent.mesh.base_agent import MeshAgent

logger = logging.getLogger(__name__)

# How deeply dispatch() may nest (an agent calling self.send(), whose target calls
# send() again, ...). Nothing in the built-in agents re-dispatches, but a cycle
# between two future agents would otherwise recurse until RecursionError and log a
# traceback at every level.
MAX_DISPATCH_DEPTH = 8
_dispatch_depth: "contextvars.ContextVar[int]" = contextvars.ContextVar("mesh_dispatch_depth", default=0)


class AgentMesh:

    def __init__(self):
        self._agents: Dict[str, MeshAgent] = {}   # name → agent
        self._capability_index: Dict[AgentCapability, List[str]] = {}  # cap → [agent_names]

    def register(self, agent: MeshAgent) -> None:
        agent._mesh = self
        self._agents[agent.NAME] = agent
        for cap in agent.CAPABILITIES:
            self._capability_index.setdefault(cap, [])
            if agent.NAME not in self._capability_index[cap]:
                self._capability_index[cap].append(agent.NAME)
        logger.info("AgentMesh registered '%s' with capabilities: %s",
                    agent.NAME, [c.value for c in agent.CAPABILITIES])

    def dispatch(self, message: AgentMessage) -> AgentMessage:
        """
        Route message to capable agent.
        If to_agent is specified, routes directly to that agent.
        Otherwise routes to the first registered agent for the capability.
        """
        start = time.time()

        # Direct routing. A named agent that is not registered, or does not offer the
        # capability, is an error — it used to fall through to capability routing, so
        # a mistyped to_agent silently ran the request on a different agent.
        if message.to_agent:
            agent = self._agents.get(message.to_agent)
            if agent is None:
                logger.warning("No agent named '%s'", message.to_agent)
                return message.reply(error=f"No agent registered with the name '{message.to_agent}'")
            if not agent.supports(message.capability):
                return message.reply(
                    error=f"Agent '{message.to_agent}' does not offer capability '{message.capability.value}'"
                )
        else:
            # Capability-based routing
            names = self._capability_index.get(message.capability, [])
            if not names:
                logger.warning("No agent for capability '%s'", message.capability.value)
                return message.reply(error=f"No agent registered for capability '{message.capability.value}'")
            agent = self._agents[names[0]]

        depth = _dispatch_depth.get()
        if depth >= MAX_DISPATCH_DEPTH:
            logger.error("Mesh dispatch depth %d exceeded for '%s' -> '%s'",
                         depth, message.capability.value, agent.NAME)
            return message.reply(error=f"Mesh dispatch nested more than {MAX_DISPATCH_DEPTH} levels deep; refusing")

        message.status = "processing"
        token = _dispatch_depth.set(depth + 1)
        try:
            reply = agent.handle(message)
            if reply is None:
                raise RuntimeError(f"agent '{agent.NAME}' returned no reply")
            reply.status = "done" if reply.error is None else "error"
        except Exception as e:
            logger.exception("Agent '%s' failed handling '%s': %s",
                             agent.NAME, message.capability.value, e)
            reply = message.reply(error=str(e))
        finally:
            _dispatch_depth.reset(token)

        elapsed = round((time.time() - start) * 1000, 1)
        logger.debug("Mesh dispatch: %s → %s in %sms", message.capability.value, agent.NAME, elapsed)
        return reply

    def broadcast(self, capability: AgentCapability, payload) -> List[AgentMessage]:
        """Send to ALL agents capable of handling this capability."""
        names = self._capability_index.get(capability, [])
        replies = []
        for name in names:
            msg = AgentMessage(capability=capability, payload=payload, from_agent="broadcast")
            try:
                reply = self._agents[name].handle(msg)
                replies.append(reply)
            except Exception as e:
                logger.warning("Broadcast to '%s' failed: %s", name, e)
        return replies

    def list_agents(self) -> List[dict]:
        return [
            {
                "name":         name,
                "capabilities": [c.value for c in agent.CAPABILITIES],
            }
            for name, agent in self._agents.items()
        ]

    def list_capabilities(self) -> Dict[str, List[str]]:
        return {cap.value: names for cap, names in self._capability_index.items()}


# ── Singleton mesh (used by agents in default initialization) ──────────────────
_default_mesh: Optional[AgentMesh] = None


def get_default_mesh() -> AgentMesh:
    global _default_mesh
    if _default_mesh is None:
        _default_mesh = AgentMesh()
        _register_builtin_agents(_default_mesh)
    return _default_mesh


def _register_builtin_agents(mesh: AgentMesh) -> None:
    """Register all built-in mesh agents."""
    try:
        from agent.mesh.release_intelligence_agent import ReleaseIntelligenceAgent
        mesh.register(ReleaseIntelligenceAgent(mesh))
    except Exception as e:
        logger.warning("Could not register ReleaseIntelligenceAgent: %s", e)

    try:
        from agent.mesh.quality_mesh_agent import QualityMeshAgent
        mesh.register(QualityMeshAgent(mesh))
    except Exception as e:
        logger.warning("Could not register QualityMeshAgent: %s", e)

    try:
        from agent.mesh.knowledge_mesh_agent import KnowledgeMeshAgent
        mesh.register(KnowledgeMeshAgent(mesh))
    except Exception as e:
        logger.warning("Could not register KnowledgeMeshAgent: %s", e)
