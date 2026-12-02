---
name: security-data-governance
description: Use when designing or reviewing tenant and regional isolation, authentication and sessions, authorisation, secrets and keys, logging, data classification, retention, deletion, lineage and supply-chain security for QAVA, and when separating implemented controls from target-state ones.
---

Sources read 2026-12-01; gaps at the end. **Never present target controls as implemented.** Implemented baseline: `docs/reference/security-controls.md`, `privacy-data-governance.md`, `tenant-scope.md`. Review agent: `security-reviewer`; code review method: `owasp-security`.

## Tenant isolation (OWASP Multi-Tenant cheat sheet, Azure guidance)
- Derive tenant from the verified identity; client tenant ids are selectors only; include tenant in lookups where ownership is tenant-specific; other-tenant objects answer 404; raw SQL and bulk statements carry explicit predicates.
- Caches keyed by tenant and permission version, authorise before cache read; background jobs bind tenant from trusted metadata and re-authorise at the consumer.
- Tests: cross-tenant denial per table, two tenants over reused connections, restore one tenant from a shared backup. https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html ; https://learn.microsoft.com/en-us/azure/architecture/guide/multitenant/considerations/tenancy-models
- Postgres RLS (target-state for QAVA, not implemented: scoping is in application code): ENABLE and FORCE RLS, request role not superuser/BYPASSRLS, (house practice, not stated on the cited page: tenant setting via `SET LOCAL` per transaction and policies that fail closed; the page itself states default-deny when no policy exists); unique and FK checks bypass policies. https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- Regional isolation: no primary source read (tenant-specific keys, backup and geography pointers only from Azure).

## Authentication and authorisation
- NIST 800-63B: long passwords (15 single-factor), no composition rules, blocklist, allow password managers/autofill (SHALL) and paste (SHOULD), salted hash, cap consecutive failed attempts (the page's limit is 100). https://pages.nist.gov/800-63-4/sp800-63b.html
- Sessions: ids with at least 64 bits of entropy from a CSPRNG (128 bits recommended), Secure/HttpOnly/SameSite, server-side idle and absolute timeouts, regenerate on privilege change, invalidate on logout. https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html
- Authorisation: deny by default, check every request and every object (IDOR), centralised, keep consistent parseable access-control logs, test it. https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html
- SSRF: allow-list, resolve and pin the validated IP, keep Host/SNI, no redirects, normalise mapped IPv6. QAVA implements this in `core/url_safety.py`.

## Keys, secrets, logs, data
- One purpose per key; KEK wraps DEKs; destroy all copies including backups; documented compromise plan; log manual rotations. (QAVA: `scripts/rotate_fernet_key.py`.) https://cheatsheetseries.owasp.org/cheatsheets/Key_Management_Cheat_Sheet.html
- No secrets in code or logs (committed env files: house rule, not on the cited page); short-lived credentials; pre-commit secret detection. https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html
- Logs never hold tokens, passwords, PII; sanitise CR/LF; restrict read access; retention neither shorter nor longer than required.
- GDPR Art. 5: minimisation, storage limitation, integrity, accountability. https://gdpr-info.eu/art-5-gdpr/

## Frameworks and supply chain
OWASP Top 10:2025 (A01 access control, A03 supply-chain failures), LLM Top 10 2025, ASVS 5.0.0 (cite as `v5.0.0-<id>`), NIST 800-53 Rev 5, SLSA levels, OpenSSF Scorecard checks (branch protection, pinned dependencies, read-only workflow tokens, dependency updates).

UNREAD: AWS SaaS Lens practices, NIST 800-88 Rev 2 and 800-122, OWASP data classification (404), ASVS chapters, data-lineage guidance, AI RMF text. Classification, masking, retention and lineage guidance therefore remains thin: treat as a gap.
