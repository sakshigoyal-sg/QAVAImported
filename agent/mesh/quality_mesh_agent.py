"""
QualityMeshAgent — mesh agent for AI output evaluation and KB quality.

Handles:
  - EVALUATE_JOB: score a job output using EvaluationEngine
  - SCORE_KB: evaluate and update confidence for a KB entry
  - APPROVE_KB: approve a KB entry (RBAC-checked if user_id provided)
"""
from agent.mesh.base_agent import MeshAgent
from agent.mesh.protocol import AgentCapability, AgentMessage


class QualityMeshAgent(MeshAgent):
    NAME = "quality_mesh_agent"
    CAPABILITIES = [
        AgentCapability.EVALUATE_JOB,
        AgentCapability.SCORE_KB,
        AgentCapability.APPROVE_KB,
    ]

    def handle(self, message: AgentMessage) -> AgentMessage:
        if message.capability == AgentCapability.EVALUATE_JOB:
            return self._evaluate_job(message)
        if message.capability == AgentCapability.SCORE_KB:
            return self._score_kb(message)
        if message.capability == AgentCapability.APPROVE_KB:
            return self._approve_kb(message)
        return message.reply(error=f"Unhandled capability: {message.capability}")

    def _evaluate_job(self, message: AgentMessage) -> AgentMessage:
        payload = message.payload or {}
        try:
            result = self.evaluation.evaluate(
                job_type=payload.get("job_type", ""),
                output=payload.get("output", {}),
            )
            return message.reply(result={
                "overall":    result.overall,
                "dimensions": result.dimensions,
                "notes":      result.notes,
                "method":     result.method,
            })
        except Exception as e:
            return message.reply(error=str(e))

    def _score_kb(self, message: AgentMessage) -> AgentMessage:
        payload = message.payload or {}
        kb_id    = payload.get("kb_id", "")
        job_type = payload.get("job_type", "test_generation")
        output   = payload.get("output", {})
        try:
            result = self.evaluation.evaluate(job_type=job_type, output=output)
            if result.overall is None:
                # Nothing was measured, so nothing is written — the reply says so
                # instead of reporting a confidence that was never applied.
                return message.reply(error=(
                    f"Output of job_type {job_type!r} could not be scored ({result.method}); "
                    f"KB entry {kb_id!r} confidence left unchanged."
                ))
            self.evaluation.update_kb_confidence(kb_id, result)
            return message.reply(result={"kb_id": kb_id, "new_confidence": result.overall})
        except Exception as e:
            return message.reply(error=str(e))

    def _approve_kb(self, message: AgentMessage) -> AgentMessage:
        payload     = message.payload or {}
        kb_id       = payload.get("kb_id", "")
        reviewer_id = payload.get("reviewer_id", 0)
        notes       = payload.get("notes", "")
        try:
            from core.knowledge_base import KnowledgeBase
            ok = KnowledgeBase().approve_entry(kb_id, reviewer_id=reviewer_id, notes=notes)
            return message.reply(result={"kb_id": kb_id, "approved": ok})
        except Exception as e:
            return message.reply(error=str(e))
