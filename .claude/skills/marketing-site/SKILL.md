---
name: marketing-site
description: Use when changing the public marketing site or event booth under static/marketing: pages, the security and certifications page, product-tab animation bundles, fonts, leads form, CSP. Copy rules live in frontend-content-council.
---

# Marketing site

- Location `static/marketing/` (`oracle-ai-site/`, `infobeans-oracle-ai/`); public pages need no login; the event booth is `event-26d-impact/` (design: `docs/architecture/event-26d-impact.md`).
- Claims about InfoBeans' certifications (ISO/IEC 27001, SOC 2 Type II, CMMI Level 5 and others) describe InfoBeans as an organisation, not the product; use official marks and say so.
- Fonts are self-hosted from `assets/fonts/`; do not load Google fonts (visitor IP privacy).
- `'unsafe-eval'` in the CSP is allowed only for `/assets/videos/*.html` animation bundles; never extend it.
- Public routes must be in the allow-list of `tests/test_api_authz_matrix.py`; leads are append-only (`event_leads`), no CRM is connected, the privacy notice is a placeholder pending legal review.
- Never show internal data (test library, internal classification) on public pages.
- Copy: apply `frontend-content-council` before finishing. Tests: `tests/test_marketing_leads.py`, `tests/test_event_catalogue.py`, `tests/test_event_leads.py`.
