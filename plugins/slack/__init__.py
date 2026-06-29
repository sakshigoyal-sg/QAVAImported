"""
Slack plugin — sends job completion notifications to a Slack webhook.

Config keys:
  webhook_url  — Slack Incoming Webhook URL
  channel      — optional channel override
"""
import logging

import httpx

from plugins.base import Plugin, Capability

logger = logging.getLogger(__name__)


class SlackPlugin(Plugin):
    name = "slack"
    version = "1.0"
    capabilities = [Capability.NOTIFY_COMPLETION]

    def configure(self, config: dict) -> None:
        self.webhook_url = config.get("webhook_url", "")
        self.channel     = config.get("channel", "")

    async def execute(self, capability: Capability, payload: dict) -> dict:
        if capability == Capability.NOTIFY_COMPLETION:
            return await self._notify(payload)
        raise NotImplementedError(f"Slack plugin does not support {capability}")

    async def _notify(self, payload: dict) -> dict:
        if not self.webhook_url:
            return {"success": False, "error": "Slack webhook_url not configured"}

        job_type = payload.get("job_type", "job")
        status   = payload.get("status", "complete")
        module   = payload.get("module", "")
        stats    = payload.get("stats", {})
        job_id   = payload.get("job_id", "")

        emoji = ":white_check_mark:" if status == "complete" else ":x:"
        tc_count = stats.get("total_test_cases", stats.get("tc_count", ""))
        detail = f" — {tc_count} test cases" if tc_count else ""

        message = {
            "text": f"{emoji} *Oracle AI Platform* — {job_type.replace('_', ' ').title()} {status}{detail}",
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": (
                            f"{emoji} *{job_type.replace('_', ' ').title()}* completed\n"
                            f"Module: `{module or 'All'}`{detail}\n"
                            f"Job ID: `{job_id}`"
                        ),
                    },
                }
            ],
        }
        if self.channel:
            message["channel"] = self.channel

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(self.webhook_url, json=message)
                return {"success": resp.status_code == 200}
        except Exception as e:
            logger.warning("Slack notification failed: %s", e)
            return {"success": False, "error": str(e)}
