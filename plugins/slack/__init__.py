"""
Slack plugin — sends job completion notifications to a Slack webhook.

Config keys:
  webhook_url  — Slack Incoming Webhook URL
  channel      — optional channel override
"""
import asyncio
import logging

import httpx

from plugins.base import Plugin, Capability

logger = logging.getLogger(__name__)


def _mrkdwn(text) -> str:
    """Escape the three characters Slack treats as control syntax, so a job type or module name
    typed by a user cannot inject <!channel> / <@user> mentions or links into the message."""
    return str(text if text is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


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

        # The webhook URL is a credential (anyone holding it can post to the channel) and the
        # caller supplies it, so it is checked here and not only by the route in front of us.
        # Pinned to the validated IP so a DNS record that changes between this check and the
        # connect below can't retarget the request (DNS rebinding).
        from core.url_safety import resolve_pinned_target, UnsafeURLError
        try:
            pinned = await asyncio.to_thread(resolve_pinned_target, self.webhook_url, label="Slack webhook URL")
        except UnsafeURLError as e:
            return {"success": False, "error": str(e)}

        payload  = payload if isinstance(payload, dict) else {}
        # Title-case the RAW text and escape afterwards ("&lt;" would be mangled into "&Lt;").
        job_type = str(payload.get("job_type") or "job")
        status   = _mrkdwn(payload.get("status") or "complete")
        module   = _mrkdwn(payload.get("module") or "")
        stats    = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
        job_id   = _mrkdwn(payload.get("job_id") or "")

        # "complete" is the success status the job store uses; anything else is a failure to flag.
        emoji = ":white_check_mark:" if payload.get("status", "complete") == "complete" else ":x:"
        tc_count = stats.get("total_test_cases", stats.get("tc_count", ""))
        detail = f" — {_mrkdwn(tc_count)} test cases" if tc_count else ""
        title = _mrkdwn(job_type.replace("_", " ").title())
        verb = "completed" if payload.get("status", "complete") == "complete" else _mrkdwn(payload.get("status"))

        message = {
            "text": f"{emoji} *Oracle AI Platform* — {title} {status}{detail}",
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": (
                            f"{emoji} *{title}* {verb}\n"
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
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                resp = await client.post(pinned.request_url, json=message,
                                          headers=pinned.extra_headers, extensions=pinned.extensions)
            if resp.status_code == 200:
                return {"success": True}
            return {"success": False, "error": f"Slack returned HTTP {resp.status_code}."}
        except Exception as e:
            # Never log or return the exception text: for HTTP errors it contains the webhook URL.
            logger.warning("Slack notification failed (%s)", type(e).__name__)
            return {"success": False, "error": f"Request to Slack failed ({type(e).__name__})."}
