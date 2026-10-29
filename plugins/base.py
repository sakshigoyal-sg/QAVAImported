"""
Base plugin interface for the Oracle AI Engineering Platform.

All integrations (Jira, ALM, Zephyr, Confluence, Slack, etc.) implement
this interface. The PluginRegistry discovers and dispatches to them.

Plugin lifecycle:
  1. Class defined in plugins/<name>/__init__.py
  2. PluginLoader discovers it at startup
  3. configure(config) called with per-project settings from DB
  4. execute(capability, payload) called for each action

Example:
    class JiraPlugin(Plugin):
        name = "jira"
        version = "1.0"
        capabilities = [Capability.EXPORT_TEST_CASES, Capability.SYNC_EXECUTION_RESULTS]

        def configure(self, config: dict) -> None:
            self.jira_url   = config["url"]
            self.username   = config["username"]
            self.api_token  = config["api_token"]
            self.project_key = config.get("project_key", "")

        async def execute(self, capability: "Capability", payload: dict) -> dict:
            if capability == Capability.EXPORT_TEST_CASES:
                return await self._export_test_cases(payload)
            raise NotImplementedError(f"{self.name} does not support {capability}")
"""
from abc import ABC, abstractmethod
from enum import Enum
from typing import List


class Capability(str, Enum):
    EXPORT_TEST_CASES     = "export_test_cases"
    EXPORT_IMPACT_REPORT  = "export_impact_report"
    EXPORT_FDD            = "export_fdd"
    NOTIFY_COMPLETION     = "notify_completion"
    INGEST_REQUIREMENTS   = "ingest_requirements"
    SYNC_EXECUTION_RESULTS = "sync_execution_results"
    PUBLISH_DOCUMENT      = "publish_document"
    SYNC_LEAD             = "sync_lead"


class Plugin(ABC):
    name:         str = ""
    version:      str = "1.0"
    capabilities: List[Capability] = []

    def configure(self, config: dict) -> None:
        """Configure the plugin with per-project settings. Override as needed."""

    @abstractmethod
    async def execute(self, capability: Capability, payload: dict) -> dict:
        """Execute a capability. Must return a dict with at least {"success": bool}."""

    def supports(self, capability: Capability) -> bool:
        return capability in self.capabilities

    def info(self) -> dict:
        return {
            "name":         self.name,
            "version":      self.version,
            "capabilities": [c.value for c in self.capabilities],
        }
