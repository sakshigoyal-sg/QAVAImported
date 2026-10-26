"""
CRM plugin stub — no real CRM is wired up yet.

Built for the Oracle AI World 2026-10-25 event booth lead-capture page
(static/marketing/oracle-ai-site/event/26d-impact/). Leads are stored in our
own database today (core/database.py's event_leads table,
POST /api/event/26d-impact/leads) and exported as CSV for manual import
(GET /api/event/26d-impact/leads/export). This plugin exists so a real
CRM can be wired in later without touching the lead-capture route at all —
it is registered but inert until configured.

To activate against a real CRM:
  1. Decide which CRM (Salesforce / HubSpot / Zoho / other) and get InfoBeans
     to supply its API base URL and an API key/token scoped to lead/contact
     creation only.
  2. Set CRM_BASE_URL and CRM_API_KEY in .env (never hardcode them here).
  3. Implement _push() below against that CRM's real contact/lead API,
     validating `base_url` through core/url_safety.py::validate_outbound_url
     before any outbound call (same rule every other outbound plugin follows).
  4. Call plugin_registry.get("crm").execute(Capability.SYNC_LEAD, lead_dict)
     from the lead-capture route once a real implementation exists — the
     route does NOT call this today, by design, since there is nothing to
     push to yet (see docs/architecture/event-26d-impact.md).

Config keys (not yet supplied by InfoBeans — do not invent values here):
  base_url   — the CRM's API base URL
  api_key    — an API key/token scoped to lead/contact creation
  pipeline   — optional: which pipeline/list new leads should land in
"""
from plugins.base import Plugin, Capability


class CRMPlugin(Plugin):
    name = "crm"
    version = "0.1"
    capabilities = [Capability.SYNC_LEAD]

    def configure(self, config: dict) -> None:
        self.base_url = config.get("base_url", "")
        self.api_key = config.get("api_key", "")
        self.pipeline = config.get("pipeline", "")

    async def execute(self, capability: Capability, payload: dict) -> dict:
        if capability == Capability.SYNC_LEAD:
            return await self._push(payload)
        raise NotImplementedError(f"CRM plugin does not support {capability}")

    async def _push(self, lead: dict) -> dict:
        if not self.base_url or not self.api_key:
            return {"success": False,
                    "error": "CRM plugin not configured — set CRM_BASE_URL/CRM_API_KEY in .env"}
        # No real CRM has been named yet, so there is nothing to call — see
        # the module docstring for the three things needed before this can
        # do a real outbound request (CRM choice, credentials, and the
        # validate_outbound_url check on self.base_url).
        return {"success": False, "error": "CRM integration not yet implemented for any provider"}
