"""
KnowledgeMeshAgent — mesh agent for KG traversal and KB enrichment.

Handles:
  - TRAVERSE_GRAPH: BFS traversal from a start entity
  - ENRICH_KB: seed a KB entry into the Knowledge Graph
"""
from agent.mesh.base_agent import MeshAgent
from agent.mesh.protocol import AgentCapability, AgentMessage


class KnowledgeMeshAgent(MeshAgent):
    NAME = "knowledge_mesh_agent"
    CAPABILITIES = [
        AgentCapability.TRAVERSE_GRAPH,
        AgentCapability.ENRICH_KB,
    ]

    def handle(self, message: AgentMessage) -> AgentMessage:
        if message.capability == AgentCapability.TRAVERSE_GRAPH:
            return self._traverse(message)
        if message.capability == AgentCapability.ENRICH_KB:
            return self._enrich(message)
        return message.reply(error=f"Unhandled capability: {message.capability}")

    def _traverse(self, message: AgentMessage) -> AgentMessage:
        payload = message.payload or {}
        try:
            from core.knowledge_graph import KnowledgeGraph, Relation
            kg = KnowledgeGraph()
            start_id = payload.get("start_id", "")
            relation = Relation(payload.get("relation", "belongs_to"))
            direction = payload.get("direction", "outgoing")
            depth    = payload.get("depth", 2)
            results  = kg.traverse(start_id, relation, direction=direction, depth=depth)
            return message.reply(result={"entities": results, "count": len(results)})
        except Exception as e:
            return message.reply(error=str(e))

    def _enrich(self, message: AgentMessage) -> AgentMessage:
        payload = message.payload or {}
        try:
            from core.knowledge_graph import KnowledgeGraph, seed_from_kb_entry
            edges = seed_from_kb_entry(KnowledgeGraph(), payload.get("kb_entry", {}))
            stats = KnowledgeGraph().get_stats()
            return message.reply(result={"edges_added": edges, "graph_stats": stats})
        except Exception as e:
            return message.reply(error=str(e))
