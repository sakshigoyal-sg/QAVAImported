"""
Jira plugin — wraps core/jira_exporter.py in the plugin interface.

Config keys:
  url          — Jira base URL (e.g. https://company.atlassian.net)
  username     — Jira account email
  api_token    — Jira API token
  project_key  — Jira project key (e.g. QA)
  issue_type   — issue type (default: Task)
"""
from plugins.base import Plugin, Capability


class JiraPlugin(Plugin):
    name = "jira"
    version = "1.1"
    capabilities = [Capability.EXPORT_TEST_CASES, Capability.SYNC_EXECUTION_RESULTS]

    def configure(self, config: dict) -> None:
        self.jira_url    = config.get("url", "").rstrip("/")
        self.username    = config.get("username", "")
        self.api_token   = config.get("api_token", "")
        self.project_key = config.get("project_key", "")
        self.issue_type  = config.get("issue_type", "Task")

    async def execute(self, capability: Capability, payload: dict) -> dict:
        if capability == Capability.EXPORT_TEST_CASES:
            return await self._export(payload)
        if capability == Capability.SYNC_EXECUTION_RESULTS:
            return {"success": True, "message": "Execution sync via webhook — no push action needed"}
        raise NotImplementedError(f"Jira plugin does not support {capability}")

    async def _export(self, payload: dict) -> dict:
        from core.jira_exporter import export_to_jira
        test_cases = payload.get("test_cases", [])
        if not test_cases:
            return {"success": False, "error": "No test cases provided"}
        if not all([self.jira_url, self.username, self.api_token, self.project_key]):
            return {"success": False, "error": "Jira plugin not configured — missing url/username/api_token/project_key"}
        from core.url_safety import UnsafeURLError
        try:
            result = await export_to_jira(
                test_cases=test_cases,
                jira_url=self.jira_url,
                username=self.username,
                api_token=self.api_token,
                project_key=self.project_key,
                issue_type=self.issue_type,
            )
        except UnsafeURLError as e:
            return {"success": False, "error": str(e)}
        return {"success": True, **result}
