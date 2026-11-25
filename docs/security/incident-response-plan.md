# Incident response plan (G2-8)

> Written 2026-11-23. Engineering half of G2-8 — the plan's mechanics, roles, phases, and a
> tabletop-exercise script. **The customer-notification timeline and exact notification wording are
> explicitly marked PENDING LEGAL below and are placeholders, not final text** — the sheet row's own
> blocker is "Legal input on notification language," which this document does not resolve or
> pretend to resolve. Do not send the placeholder language to a real customer.

## 1. Scope

Any event that puts customer data, platform availability, or the integrity of a generated
test/config artifact at risk: a confirmed breach, a credential compromise, an outage, a data
exposure (e.g. the kind `core/security_events.py` already logs as `PERMISSION_DENIED`/
`TOKEN_REJECTED` at volume), or a vendor/LLM-provider incident affecting customer content in
transit (`ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT`, `core/enterprise_provider.py`).

## 2. Roles

| Role | Who (today, single-team reality) | Responsibility |
|---|---|---|
| Incident lead | Shailesh (or whoever is on-call once there's an on-call rotation) | Owns the incident end-to-end, declares severity, decides when it's closed |
| Engineering responder | Whoever has the relevant module's context | Containment and eradication (see §4) |
| Legal/notification owner | **Not yet named — PENDING LEGAL** | Approves and sends any customer-facing notification; owns language and timing |

**Known gap, stated**: this is a 1-2 person team today. A real on-call rotation, a paging tool, and
a named Legal contact for notification sign-off are all pending — this plan is written so those
roles can be filled in without restructuring the process once they exist.

## 3. Severity levels

Reusing the same severity vocabulary the codebase already applies to findings
(`docs/security/security-remediation-tracker.md`'s Critical/High/Medium), so the same word means
the same thing whether it's describing a code finding or a live incident:

- **Critical** — confirmed unauthorized access to customer data, or a live exploit of a known
  vulnerability, or platform-wide outage.
- **High** — strong suspicion (not yet confirmed) of the above, or a contained breach of a single
  account/project.
- **Medium** — an anomaly worth investigating (e.g. a `security_events` burst report from
  `scripts/run_monthly_maintenance.py`'s existing `login_failed` burst check) that hasn't yet shown
  evidence of actual compromise.

## 4. Phases

1. **Detection** — from `scripts/ops_healthcheck.py` (if an alert webhook is wired in),
   `core/security_events.py`'s rate-capped WARNING logs, `scripts/run_monthly_maintenance.py`'s
   `login_failed` burst report, `scripts/run_vuln_scan.py`'s (G3-5, new) overdue-finding alert, a
   customer report, or a team member noticing something.
2. **Triage** — incident lead assigns severity (§3) within the hour for Critical/High.
3. **Containment** — stop the bleeding without destroying evidence: revoke sessions
   (`core.auth_store.revoke_all_user_tokens`, already wired to `/auth/logout-all` and the admin
   password-reset route), rotate the Fernet key (`scripts/rotate_fernet_key.py`) if secrets are
   suspected compromised, disable the affected account/project membership
   (`core.database.remove_project_member`/`update_user_role`) — use existing tooling, don't
   improvise ad-hoc fixes mid-incident.
4. **Eradication** — fix the root cause (patch the vulnerability, close the access path).
5. **Recovery** — restore normal operation; verify with `scripts/ops_healthcheck.py` and, for a
   data-integrity concern, a restore drill against the relevant backup
   (`scripts/restore_portal_data.py`, already tested in `tests/test_ops_backup_restore.py`).
6. **Post-incident review** — within 5 business days of closure: what happened, what worked, what
   didn't, and whether this plan itself needs an update. Written up and kept (a new, lightweight
   doc per incident — `docs/security/incidents/<date>-<short-name>.md`, not invented here since no
   incident has happened yet to seed the format from).

## 5. Customer notification — PENDING LEGAL

**Everything in this section is a structural placeholder, not approved language or a committed
timeline.** QAVA, as a processor, owes its controller customers notification "without undue delay"
per its processor obligations (the sheet row's own wording) — the engineering half of that is
knowing *who* to notify and *how fast the mechanism can move*; the legal half (exact SLA in hours,
exact wording, which incidents trigger notification at all, regulatory notification obligations
beyond the customer relationship) is Legal's call, same dependency the G2-14/G2-17 Legal-owned rows
already carry.

- **Mechanism** (built, usable once Legal approves the content): a notification would be sent to
  the customer's designated contact (not yet collected — part of `CUS-1`'s vendor/security
  questionnaire discovery) via the same channel conventions as the rest of the platform — email,
  not an in-product banner, since an incident serious enough to notify over may coincide with a
  platform outage.
- **Placeholder draft structure** (for Legal to redline, not to send as-is):
  > Subject: [PLACEHOLDER — Legal to approve] Security notice regarding your QAVA account
  > We are writing to inform you of [incident description — Legal to define what level of detail
  > is appropriate] that occurred on [date]. [Legal to add: scope of data affected, what we have
  > done, what the customer should do, contact point for questions.]
- **Timeline**: no numeric SLA is stated here on purpose — "without undue delay" needs Legal's
  interpretation against the actual contractual/regulatory obligations per customer (which don't
  exist yet per `CUS-1`/`G2-11`/`G2-14`), not an engineering guess.

## 6. Tabletop exercise (acceptance test for this row)

A tabletop exercise is a walkthrough, not a live-fire drill — no real system is touched.

**Suggested first scenario**: "A pip-audit finding on a direct dependency has been overdue past its
SLA for 10 days (`scripts/run_vuln_scan.py`, G3-5) and a teammate notices unusual outbound traffic
in the application logs the same week."

Run through phases 1-6 above as a conversation: who gets paged, what severity is assigned, what
containment steps would actually be run (naming the real scripts/commands, as §4 does), and where
the process breaks down because a role or tool doesn't exist yet (§2's named gaps). Write the
outcome into `docs/security/incidents/2026-11-23-tabletop-1.md` (or the date actually run) as the
first entry in that format, closing this row's acceptance test honestly — a tabletop that surfaces
real gaps and names them is the correct outcome, not one that reports everything went smoothly.
