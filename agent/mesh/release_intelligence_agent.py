"""
ReleaseIntelligenceAgent — mesh agent for Oracle release intelligence.

Handles:
  - COMPARE_RELEASES: diff two Oracle releases from KB data
  - COMPUTE_READINESS: score project readiness for an upgrade
  - PREDICT_REGRESSION: find at-risk test cases from an impact result
"""
from agent.mesh.base_agent import MeshAgent
from agent.mesh.protocol import AgentCapability, AgentMessage


class ReleaseIntelligenceAgent(MeshAgent):
    NAME = "release_intelligence_agent"
    CAPABILITIES = [
        AgentCapability.COMPARE_RELEASES,
        AgentCapability.COMPUTE_READINESS,
        AgentCapability.PREDICT_REGRESSION,
    ]

    def handle(self, message: AgentMessage) -> AgentMessage:
        if message.capability == AgentCapability.COMPARE_RELEASES:
            return self._compare(message)
        if message.capability == AgentCapability.COMPUTE_READINESS:
            return self._readiness(message)
        if message.capability == AgentCapability.PREDICT_REGRESSION:
            return self._regression(message)
        return message.reply(error=f"Unhandled capability: {message.capability}")

    def _compare(self, message: AgentMessage) -> AgentMessage:
        payload = message.payload or {}
        try:
            from core.oracle_intelligence import OracleReleaseIntelligence
            # VAPT-006: scope KB reads to the payload's project (verified by
            # POST /api/agents/mesh/dispatch via resolve_scope); with no
            # project, fail closed to shared (global/infobeans) content only.
            _pid = payload.get("project_id")
            _scope = [str(_pid)] if _pid not in (None, "") else []
            delta = OracleReleaseIntelligence(visible_project_ids=_scope).compare_releases(
                payload.get("from_release", ""),
                payload.get("to_release", ""),
            )
            return message.reply(result=delta.to_dict())
        except Exception as e:
            return message.reply(error=str(e))

    def _readiness(self, message: AgentMessage) -> AgentMessage:
        payload = message.payload or {}
        try:
            from core.readiness_engine import compute_readiness_score
            report = compute_readiness_score(
                payload.get("impact_result", {}),
                project_id=payload.get("project_id", ""),
                release=payload.get("release", ""),
            )
            return message.reply(result=report.to_dict())
        except Exception as e:
            return message.reply(error=str(e))

    def _regression(self, message: AgentMessage) -> AgentMessage:
        payload = message.payload or {}
        try:
            from core.regression_predictor import RegressionPredictor
            result = RegressionPredictor().predict(
                payload.get("impact_result", {}),
                project_id=payload.get("project_id", ""),
                top_n=payload.get("top_n", 30),
            )
            return message.reply(result=result)
        except Exception as e:
            return message.reply(error=str(e))
