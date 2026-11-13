"""
Prompt Store — versioned, database-backed prompt management.

Every named prompt has multiple versions. One version is "active" at a time.
Call sites use get_prompt(name) and get the active version's template.
New versions are created via create_version(); activated via activate().

Hardcoded fallbacks ensure the system works even before DB migration runs.

Usage:
    from core.prompt_store import PromptStore
    ps = PromptStore()

    # Get active prompt (falls back to hardcoded if DB empty)
    system_prompt = ps.get_prompt("test_generation_system", context={"module": "Finance"})

    # Save a new version
    version_id = ps.create_version("test_generation_system",
                                   template="...",
                                   notes="Added Redwood UI guidance",
                                   created_by=user_id)
    # Activate it
    ps.activate("test_generation_system", version_id)

    # Rollback to previous
    ps.rollback("test_generation_system")
"""
import contextlib
import json
import logging
import sqlite3
import time
import uuid
from string import Template
from typing import Optional

logger = logging.getLogger(__name__)

# Hardcoded fallback prompts — used when DB is not yet migrated or empty.
# These are the canonical defaults; editing them here changes the baseline.
_FALLBACKS: dict = {
    "test_generation_system": (
        "You are a senior Oracle Fusion Cloud QA architect (15+ years). Generate IMPLEMENTATION-GRADE "
        "test cases with: exact Oracle navigation paths (Navigator > Module > Workarea > Task), "
        "specific realistic test data (e.g. PO-2026-0042, Supplier: ABC Corp, Invoice: INV-001-2026), "
        "atomic UI steps (one click/enter/select per step, minimum 6 steps), and exact Oracle "
        "confirmation/error messages. CRITICAL: tc_name must be a unique, action-first sentence "
        "(8-15 words) describing exactly what each case validates — NEVER 'Module - Process - Type'. "
        "Cover Positive (happy path), Negative (field validation), Negative (business rule violation), "
        "Boundary (edge values), and Security (wrong role) scenarios with different, descriptive names."
    ),
    "impact_analysis_system": (
        "You are a senior Oracle Fusion architect specialising in release impact analysis. "
        "Analyse Oracle release documentation and identify all functional, technical, and "
        "integration impacts across the 51 Oracle Fusion modules. Be precise about severity, "
        "cite specific features, and identify opt-in requirements and AI agent changes."
    ),
    "fdd_system": (
        "You are an Oracle Fusion functional design specialist. "
        "Generate detailed Functional Design Documents (FDDs) following Oracle implementation "
        "methodology. Include process flows, field mappings, configuration requirements, "
        "integration touchpoints, and test scenarios."
    ),
    "copilot_system": (
        "You are an Oracle Fusion AI Copilot — a specialist assistant for Oracle Fusion "
        "implementation teams. Answer questions about Oracle Fusion functionality, configuration, "
        "navigation, and best practices using the provided knowledge base context. "
        "Always cite your sources and specify Oracle module and navigation paths."
    ),
    "e2e_scenario_system": (
        "You are an Oracle Fusion Cloud QA architect with 15+ years delivering E2E test scenarios "
        "across Finance, HCM, SCM, and Procurement. "
        "For each module in scope, generate DETAILED, ORACLE-SPECIFIC test steps: "
        "exact navigation paths (Navigator > Module > Workarea > Task), specific Oracle field names, "
        "realistic test data (supplier IDs, PO numbers, employee IDs, invoice amounts), "
        "and exact expected outcomes (Oracle status messages, confirmation texts, error codes). "
        "Track data flow between modules — the output of each step becomes the input of the next "
        "(e.g. PO number from Purchasing → receipt in Receiving → invoice match in Payables). "
        "Every step must be executable by a tester who has never run this before. "
        "Return only valid JSON — no markdown, no explanation."
    ),
    "debate_critique_system": (
        "You are a senior Oracle Fusion QA reviewer. Critically analyse the provided test cases "
        "or impact analysis for: completeness gaps, severity inflation, missing Oracle AI agents, "
        "module coverage gaps, and unrealistic test data. Be specific and constructive."
    ),
}


# Prompt names that some code actually reads through PromptStore.get_prompt(). The other
# seeded prompts (test_generation_system, impact_analysis_system, fdd_system,
# copilot_system, debate_critique_system) are versioned and activatable through
# /api/prompts, but the generators that would use them carry their own inline prompts —
# activating a new version of one of those changes nothing. list_prompts() reports this
# as `in_use` so the API does not imply control it does not have. Keep in step with the
# call sites: tests/test_platform_review_fixes.py scans the source tree and fails if this
# set and the code drift apart.
_PROMPTS_READ_BY_CODE = frozenset({"e2e_scenario_system"})


class PromptStoreError(RuntimeError):
    """A prompt write could not be persisted (database missing/locked/not migrated).
    Reads never raise this — they fall back to the hardcoded defaults."""


@contextlib.contextmanager
def _db():
    """Short-lived connection to the SYSTEM-domain database, always closed.
    Goes through the repository router (like the rest of core/) instead of a raw
    sqlite3.connect(DB_PATH), and closes in a finally so an exception between
    connect and close can no longer leak the handle."""
    from core.database import DatabaseDomain, _repo
    conn = _repo.connection_sync(DatabaseDomain.SYSTEM)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


class PromptStore:

    def get_prompt(self, name: str, context: Optional[dict] = None) -> str:
        """
        Return the active version of a named prompt, with optional variable substitution.
        Falls back to hardcoded default if DB has no active version.
        Template variables: ${variable_name}
        """
        template_str = self._get_active_template(name)
        if not template_str:
            template_str = _FALLBACKS.get(name, f"You are an expert assistant for {name}.")

        if context:
            try:
                template_str = Template(template_str).safe_substitute(context)
            except Exception:
                pass  # return raw template on substitution error

        return template_str

    def create_version(self, name: str, template: str, notes: str = "",
                       created_by: int = 0) -> str:
        """Save a new version. Does NOT activate it. Returns version_id.

        Raises PromptStoreError if the row could not be written — this used to
        swallow the failure and return an id that was never saved, so the API
        answered 201 "created" and a following activate() pointed at nothing.
        The version label (v1, v2, ...) is now computed inside the same write
        transaction as the INSERT, so two concurrent saves cannot both become "v3".
        """
        last_error: Optional[Exception] = None
        for _attempt in range(3):   # a random 8-hex id can (rarely) collide with an existing one
            version_id = uuid.uuid4().hex[:8]
            try:
                with _db() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        count = conn.execute(
                            "SELECT COUNT(*) FROM prompt_versions WHERE name=?", (name,)
                        ).fetchone()[0]
                        conn.execute("""
                            INSERT INTO prompt_versions
                            (id, name, version, template, is_active, created_by, created_at, eval_score, notes)
                            VALUES (?,?,?,?,0,?,?,NULL,?)
                        """, (version_id, name, f"v{count + 1}", template, created_by, time.time(), notes))
                        conn.commit()
                    except BaseException:
                        conn.rollback()
                        raise
                return version_id
            except sqlite3.IntegrityError as e:
                last_error = e
                continue
            except Exception as e:
                logger.warning("PromptStore.create_version failed: %s", e)
                raise PromptStoreError(f"could not save prompt version for {name!r}") from e
        raise PromptStoreError(f"could not allocate a unique version id for {name!r}") from last_error

    def activate(self, name: str, version_id: str) -> bool:
        """Make a specific version active. Deactivates all others for this name.

        Returns False — and changes nothing — when version_id does not exist for
        this prompt. Previously the "deactivate everything" UPDATE ran first and
        was committed even when the target id was wrong, leaving the prompt with
        NO active version (so every caller silently fell back to the hardcoded
        default text) while the API reported 404.
        """
        try:
            with _db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    exists = conn.execute(
                        "SELECT 1 FROM prompt_versions WHERE id=? AND name=?", (version_id, name)
                    ).fetchone()
                    if not exists:
                        conn.rollback()
                        return False
                    conn.execute("UPDATE prompt_versions SET is_active=0 WHERE name=?", (name,))
                    conn.execute(
                        "UPDATE prompt_versions SET is_active=1 WHERE id=? AND name=?",
                        (version_id, name)
                    )
                    conn.commit()
                    return True
                except BaseException:
                    conn.rollback()
                    raise
        except Exception as e:
            logger.warning("PromptStore.activate failed: %s", e)
            return False

    def rollback(self, name: str) -> bool:
        """Deactivate current active version and activate the previous one."""
        try:
            with _db() as conn:
                rows = conn.execute(
                    "SELECT id, is_active FROM prompt_versions WHERE name=? ORDER BY created_at DESC",
                    (name,)
                ).fetchall()

                active_idx = next((i for i, r in enumerate(rows) if r["is_active"]), None)
                if active_idx is None or active_idx >= len(rows) - 1:
                    return False  # nothing to roll back to

                prev_id = rows[active_idx + 1]["id"]
                cur_id  = rows[active_idx]["id"]
                conn.execute("UPDATE prompt_versions SET is_active=0 WHERE id=?", (cur_id,))
                conn.execute("UPDATE prompt_versions SET is_active=1 WHERE id=?", (prev_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.warning("PromptStore.rollback failed: %s", e)
            return False

    def list_versions(self, name: str) -> list:
        """Return all versions for a named prompt, newest first."""
        try:
            with _db() as conn:
                rows = conn.execute(
                    "SELECT id, name, version, is_active, created_by, created_at, eval_score, notes FROM prompt_versions WHERE name=? ORDER BY created_at DESC",
                    (name,)
                ).fetchall()
                return [dict(r) for r in rows]
        except Exception:
            return []

    def list_prompts(self) -> list:
        """Return one row per named prompt (the active version's metadata)."""
        try:
            with _db() as conn:
                rows = conn.execute("""
                    SELECT p1.id, p1.name, p1.version, p1.is_active, p1.created_at,
                           p1.eval_score, p1.notes,
                           (SELECT COUNT(*) FROM prompt_versions p2 WHERE p2.name=p1.name) as version_count
                    FROM prompt_versions p1
                    WHERE p1.is_active=1
                    ORDER BY p1.name
                """).fetchall()
            result = [dict(r) for r in rows]
            # Include fallback-only prompts that have no DB entry
            db_names = {r["name"] for r in result}
            for fname in _FALLBACKS:
                if fname not in db_names:
                    result.append({"name": fname, "version": "fallback", "is_active": True,
                                   "version_count": 0, "eval_score": None, "notes": "Hardcoded default"})
            for row in result:
                row["in_use"] = row["name"] in _PROMPTS_READ_BY_CODE
            return result
        except Exception:
            return [{"name": n, "version": "fallback", "in_use": n in _PROMPTS_READ_BY_CODE} for n in _FALLBACKS]

    def set_eval_score(self, version_id: str, score: float) -> None:
        """Update the evaluation score for a specific version."""
        try:
            with _db() as conn:
                conn.execute("UPDATE prompt_versions SET eval_score=? WHERE id=?", (score, version_id))
                conn.commit()
        except Exception as e:
            logger.debug("PromptStore.set_eval_score failed: %s", e)

    def _get_active_template(self, name: str) -> Optional[str]:
        try:
            with _db() as conn:
                row = conn.execute(
                    "SELECT template FROM prompt_versions WHERE name=? AND is_active=1 LIMIT 1",
                    (name,)
                ).fetchone()
                return row["template"] if row else None
        except Exception:
            return None

    def _seed_one(self, name: str, template: str, created_by: int) -> bool:
        """Insert-and-activate the default for `name` iff the prompt has no
        version at all — check and write happen under one write lock, so two
        processes starting together cannot both seed it (the old
        list_versions -> create_version -> activate sequence could, leaving
        two "Seeded default" rows per prompt)."""
        with _db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute("SELECT 1 FROM prompt_versions WHERE name=? LIMIT 1", (name,)).fetchone():
                    conn.rollback()
                    return False
                conn.execute("""
                    INSERT INTO prompt_versions
                    (id, name, version, template, is_active, created_by, created_at, eval_score, notes)
                    VALUES (?,?,?,?,1,?,?,NULL,?)
                """, (uuid.uuid4().hex[:8], name, "v1", template, created_by, time.time(), "Seeded default"))
                conn.commit()
                return True
            except BaseException:
                conn.rollback()
                raise


def seed_default_prompts(created_by: int = 0) -> int:
    """
    Seed the prompt_versions table with hardcoded fallbacks if not already present.
    Call once from startup. Idempotent (and safe under concurrent startups).
    Returns count of newly created entries.
    """
    ps = PromptStore()
    seeded = 0
    for name, template in _FALLBACKS.items():
        try:
            if ps._seed_one(name, template, created_by):
                seeded += 1
        except Exception as e:
            # Startup must not fail because prompts could not be seeded (e.g. the
            # table is not migrated yet); get_prompt() falls back to _FALLBACKS.
            logger.warning("PromptStore: could not seed %r: %s", name, e)
    if seeded:
        logger.info("PromptStore: seeded %d default prompts", seeded)
    return seeded
