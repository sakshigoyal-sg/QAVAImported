# Wave 1 Foundation — Work-Packet Breakdown (Packet 0.4)

**Status: PLANNING ONLY. Not started.** This breaks ADR-039–046 (`docs/DECISIONS.md`,
Wave 0 / Packet 0.2) into small, ordered work packets for Wave 1. Per the
corrected delivery model, none of these packets begin implementation until
the ADRs they depend on are human-approved — this document exists so that
approval decision has something concrete to approve or send back, not so
implementation can start silently the moment it's written.

Each packet lists: the ADR(s) it implements, its scope, what it explicitly
does *not* do, and its exit proof (per the corrected model's gate table —
alternatives/trade-offs documented and a concrete pass/fail check, not a
vote).

## Ordering

Packets are ordered by dependency, matching ADR-039's migration order and
the "Platform and Trust" lane's own internal sequencing. Packets 1–3 can
start together once approved (they touch disjoint files); 4 depends on 1–3;
5–7 depend on 4.

### Packet 1.1 — Repository-interface abstraction

- **Implements:** ADR-039 (prerequisite step, not a migration step itself)
- **Scope:** Introduce a thin repository-interface layer over
  `core/database.py`'s existing functions — same function signatures
  callers already use, but routed through an interface that can point at
  SQLite or PostgreSQL depending on configuration. No behavior change for
  any existing caller.
- **Not in scope:** No actual PostgreSQL connection yet. No schema changes.
- **Exit proof:** Full existing test suite (`dev/verify.py`) still passes,
  byte-for-byte identical behavior, with the abstraction layer in place but
  still pointed at SQLite.

### Packet 1.2 — PostgreSQL schema (users/organizations/projects/environments)

- **Implements:** ADR-039, stage 1
- **Scope:** PostgreSQL DDL for the FK-root tables identified in
  `docs/architecture/wave0-baseline.md` §1 (`users`, `organizations`,
  `copilot_projects`, `project_members`, `api_keys`). Migration script with
  row-count + checksum reconciliation per `wave0-baseline.md` §3.
  Rollback rehearsal performed and recorded.
- **Not in scope:** No other domain's tables. The application does not cut
  over to reading/writing PostgreSQL for these tables yet — this packet
  proves the migration mechanics work, Packet 1.4 is the cutover.
- **Exit proof:** Row counts and checksums match SQLite exactly for all 5
  tables; rollback rehearsal restores SQLite and the app runs unmodified.

### Packet 1.3 — Durable job table schema

- **Implements:** ADR-040
- **Scope:** New `jobs` table (PostgreSQL, or SQLite if 1.2 isn't cut over
  yet — this packet's schema work doesn't strictly require 1.2 to be live)
  with `status`, `worker_id`, `heartbeat_at`, `checkpoint_json` columns and
  the atomic-claim query pattern from ADR-040.
- **Not in scope:** No worker process yet (Packet 1.5). No `JOB_STORE`
  removal yet — old and new paths coexist until 1.5 proves the new path
  works.
- **Exit proof:** A row can be inserted, claimed atomically by two
  concurrent simulated workers with only one winning, and re-claimed after
  a simulated stale heartbeat — as an isolated test, not yet wired into
  `app.py`.

### Packet 1.4 — Identity/project migration cutover

- **Implements:** ADR-039, stage 1 cutover
- **Scope:** Switch `core/database.py`'s user/org/project functions to read
  and write through Packet 1.1's repository interface pointed at
  PostgreSQL. `app.py` callers unchanged (same function signatures).
- **Not in scope:** No other domain cuts over yet.
- **Exit proof:** `dev/verify.py` passes unmodified; `test_project_isolation.py`
  passes unmodified (proves tenant-scoping behavior survived the storage
  swap); a manual smoke test of login/project-list/project-detail against
  the running app.

### Packet 1.5 — Worker process + `JOB_STORE` retirement

- **Implements:** ADR-040
- **Scope:** A worker process (can be a background asyncio task within the
  existing app process initially — no new deployment unit required) that
  claims rows from Packet 1.3's `jobs` table and drives the existing job
  functions (`run_impact_job`, `run_video_job`, etc. — unchanged internals).
  `JOB_STORE` dict removed once every job-creating route writes to the new
  table instead.
- **Not in scope:** No change to what a job *does*, only how it's
  scheduled/tracked/resumed.
- **Exit proof:** Kill the app process mid-job (real restart, not
  simulated), restart it, confirm the job resumes or is cleanly marked
  failed with a clear reason — not silently vanished from `/history`.

### Packet 1.6 — Evidence metadata table

- **Implements:** ADR-042 (metadata half only — object-storage backend
  choice remains deferred per that ADR)
- **Scope:** PostgreSQL table for evidence metadata (hash, path/URI,
  relationships, append-only). No producer wired to it yet.
- **Not in scope:** No object-storage integration. No change to
  `execution_steps`' existing `screenshot_path`/`trace_path`/`log_path`
  columns — this packet adds a new table alongside them, doesn't touch the
  existing ones.
- **Exit proof:** A hand-inserted row demonstrates the append-only
  constraint (an attempted UPDATE/DELETE on an existing row fails or is
  disallowed at the application layer).

### Packet 1.7 — KG projection refactor (partial)

- **Implements:** ADR-041
- **Scope:** Refactor `app.py::execution_webhook` (the one call site just
  touched in ADR-038) to write its counter update through a producer
  pattern instead of a direct `kg.add_entity()` mutation, proving the
  target pattern works for at least one of the two known exception call
  sites.
- **Not in scope:** `core/scenario_builder.py`'s direct-mutation call site —
  left as-is, tracked as remaining debt, not fixed in this packet.
- **Exit proof:** `tests/test_webhook_security.py` still passes unmodified
  (behavior-preserving refactor); `docs/architecture/knowledge-graph.md`'s
  Invariant 2 updated to reflect one fewer known exception.

### Packet 1.8 — Tenant-scoped repository checks

- **Implements:** ADR-045
- **Scope:** Once Packet 1.1's repository interface exists for a domain,
  add a repository-layer assertion that every read/write call includes a
  `project_id`/`user_id` scope parameter — not a silent runtime filter
  (which could mask a caller bug), a loud failure if a call site omits it.
- **Not in scope:** Does not retroactively add this to domains not yet
  migrated through Packet 1.1.
- **Exit proof:** A deliberately-introduced unscoped call in a test raises
  immediately rather than silently returning unscoped data.

## What this document does not authorize

Writing this breakdown is not authorization to start Packet 1.1. Per Wave
0's own instruction: implementation begins only after `docs/DECISIONS.md`'s
ADR-039–046 are reviewed and approved by the user, packet by packet, not as
a bulk rubber-stamp. This document's job is to make that approval concrete
and scoped, not to pre-approve itself by existing.
