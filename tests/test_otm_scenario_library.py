"""
Wave 3 Packet 1C — governed OTM Scenario Library tests (second correction
pass). Isolated temp-DB fixture only (monkeypatches core.database.DB_PATH
AND core.settings.settings.database_backend_map["identity"] to "sqlite" so
IDENTITY-domain calls — create_user_with_role/create_project/organizations
— also land in the isolated file, never real Postgres). Never touches the
real data/portal.db.

Covers: scenario titles + Oracle source snapshots, Oracle source URL trust
validation (HTTPS/hostname/credentials/control-chars/malformed), the old-
draft-schema -> corrected-schema structural migration (row preservation,
dependents, failure-mode row-count check), project-specific journey draft
add/remove/replace/reorder/reset with revision-based optimistic
concurrency (including real concurrent-edit races), global-journey/
global-scenario immutability, concurrent registration, controlled rollback
+ wrong-hash rejection, PUT full-replacement + value clearing, strict
overlay validation shared between the HTTP model and the service layer,
cross-user/cross-organization isolation (real users/projects/orgs), no
execute/run route or enabled frontend control, design-reference retrieval
exclusion, and audit records.
"""
import asyncio
import json
import sqlite3
import threading

import pytest

import core.database as _database
import core.kb_design_references as _dr
import core.knowledge_base as _kb
import core.otm_scenario_library as otm_lib
import core.settings as _settings
from core.database import search_test_cases_sync, get_full_tc_by_name_sync, find_tests_by_feature_tags_sync
from core.knowledge_graph.graph import KnowledgeGraph
from core.knowledge_graph.entity_types import EntityType
from core.knowledge_graph.relations import Relation

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_otm_scenario_library_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    dr_dir = tmp_path / "kb" / "design_references"
    dr_dir.mkdir(parents=True)
    monkeypatch.setattr(_dr, "SUBDIR_DR", dr_dir)
    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)

    # Route IDENTITY-domain calls (users/copilot_projects/organizations) to
    # the same isolated SQLite file instead of real Postgres, so the
    # tenant-isolation tests below can create real users/projects/orgs
    # without ever touching the dev database.
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")

    _database.init_kb_index()
    await _database.init_db()

    for i, s in enumerate(otm_lib.LIBRARY_SCENARIOS):
        _dr.index_design_reference_case(
            kb_entry_id=f"kb-{i:04d}", module="Transportation Management", release="26C",
            process_name=s["journey_name"],
            tc={"tc_name": f"{s['canonical_id']} — synthetic seed case", "test_type": "Positive",
                "priority": "P1", "preconditions": "", "steps": [], "expected_result": "",
                "scenario_id": s["canonical_id"], "case_id": f"{s['canonical_id']}-TC01",
                "oracle_source_refs": [{"source_id": "S01", "title": f"{s['title']} — Oracle Doc",
                                         "url": f"https://docs.oracle.com/en/cloud/saas/transportation/26c/{s['canonical_id'].lower()}.html",
                                         "status": "CITED"}]},
            source_filename="test_seed.json", run_id="seed-run", source_hash="seedhash",
            source_version="1.0", ingestion_timestamp="2026-08-22T00:00:00",
        )
    yield


async def _registered_collection():
    return await otm_lib.register_scenario_library(actor_id=1)


async def _make_user(email, role="analyst", org_id=None):
    from core.auth import hash_password
    user = await _database.create_user_with_role(
        email=email, username=email.split("@")[0], hashed_pw=hash_password("pw12345678"),
        role=role, org_id=org_id,
    )
    return user


async def _make_project(user_id, name, org_id=None):
    return await _database.create_project(user_id, name, "Client", [], org_id=org_id)


async def _make_org(name):
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.IDENTITY) as conn:
        cur = await conn.execute("INSERT INTO organizations (name, created_at) VALUES (?,?)", (name, 0.0))
        await conn.commit()
        return cur.lastrowid


# ── Scenario titles + Oracle source references ────────────────────────────

async def test_scenario_titles_are_present_and_distinct():
    await _registered_collection()
    full = await otm_lib.get_scenario_library()
    titles = [s["title"] for s in full["scenarios"]]
    assert all(t.strip() for t in titles)
    assert len(set(titles)) == len(titles)


async def test_oracle_source_snapshot_resolved_at_registration():
    await _registered_collection()
    full = await otm_lib.get_scenario_library()
    s = next(x for x in full["scenarios"] if x["canonical_id"] == "OTM-INT-005")
    assert s["oracle_source_url"] and s["oracle_source_url"].startswith("https://docs.oracle.com")
    assert s["oracle_source_title"]
    assert s["source_release"] == "26C"
    assert s["source_validation_status"] == "CITED"
    assert s["source_snapshot_hash"]
    assert s["oracle_source_refs"] and s["oracle_source_refs"][0]["url"] == s["oracle_source_url"]
    assert s["oracle_source_refs"][0]["trusted"] is True


async def test_scenario_without_resolvable_source_gets_not_documented(monkeypatch):
    # OTM-INT-001 is DESIGN_ONLY — an absent/untrusted source is allowed for
    # this maturity (unlike SOURCE_VERIFIED, see the rejection test below).
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("DELETE FROM kb_tc_index WHERE scenario_id='OTM-INT-001'")
        await conn.commit()
    monkeypatch.setattr(otm_lib, "resolve_canonical_reference", lambda cid: True)
    await _registered_collection()
    full = await otm_lib.get_scenario_library()
    s = next(x for x in full["scenarios"] if x["canonical_id"] == "OTM-INT-001")
    assert s["source_validation_status"] == "NOT_DOCUMENTED"
    assert s["oracle_source_url"] is None


# ── Oracle source URL trust validation ─────────────────────────────────────

async def test_url_validator_accepts_valid_docs_oracle_com_https():
    result = otm_lib.validate_oracle_source_url("https://docs.oracle.com/en/cloud/saas/transportation/26c/x.html")
    assert result["trusted"] is True


async def test_url_validator_rejects_javascript_url():
    result = otm_lib.validate_oracle_source_url("javascript:alert(1)")
    assert result["trusted"] is False


async def test_url_validator_rejects_data_url():
    result = otm_lib.validate_oracle_source_url("data:text/html,<script>alert(1)</script>")
    assert result["trusted"] is False


async def test_url_validator_rejects_http_not_https():
    result = otm_lib.validate_oracle_source_url("http://docs.oracle.com/en/cloud/x.html")
    assert result["trusted"] is False


async def test_url_validator_rejects_lookalike_host():
    result = otm_lib.validate_oracle_source_url("https://docs.oracle.com.attacker.example/x.html")
    assert result["trusted"] is False
    result2 = otm_lib.validate_oracle_source_url("https://evil-docs.oracle.com/x.html")
    assert result2["trusted"] is False


async def test_url_validator_rejects_embedded_credentials():
    result = otm_lib.validate_oracle_source_url("https://user:pass@docs.oracle.com/x.html")
    assert result["trusted"] is False


async def test_url_validator_rejects_control_characters():
    result = otm_lib.validate_oracle_source_url("https://docs.oracle.com/x\r\nSet-Cookie:evil.html")
    assert result["trusted"] is False


async def test_url_validator_rejects_malformed_url():
    result = otm_lib.validate_oracle_source_url("not a url at all")
    assert result["trusted"] is False
    result2 = otm_lib.validate_oracle_source_url("")
    assert result2["trusted"] is False
    result3 = otm_lib.validate_oracle_source_url(None)
    assert result3["trusted"] is False


async def test_url_validator_mixed_refs_only_trusted_becomes_primary(monkeypatch):
    # Directly exercise _resolve_source_snapshot's annotation logic via a
    # synthetic row instead of the DB, to prove mixed valid/invalid refs
    # resolve to only the trusted one as primary.
    import core.kb_design_references as _dr

    class _FakeRow(dict):
        def __getitem__(self, k):
            return dict.__getitem__(self, k)

    refs = [
        {"source_id": "S01", "title": "Bad", "url": "javascript:alert(1)", "status": "CITED"},
        {"source_id": "S02", "title": "Good", "url": "https://docs.oracle.com/good.html", "status": "URL_CHECKED"},
    ]
    row = _FakeRow(oracle_source_refs=json.dumps(refs), release="26C")

    class _FakeConn:
        def execute(self, *a, **k):
            return self
        def fetchone(self):
            return row
        def close(self):
            pass

    monkeypatch.setattr(_dr, "_conn", lambda: _FakeConn())
    snap = otm_lib._resolve_source_snapshot("OTM-FAKE-001")
    assert snap["primary_url"] == "https://docs.oracle.com/good.html"
    assert snap["validation_status"] == "URL_CHECKED"
    assert len(snap["refs"]) == 2
    assert snap["refs"][0]["trusted"] is False
    assert snap["refs"][1]["trusted"] is True


async def test_registration_rejects_source_verified_scenario_with_no_trusted_source(monkeypatch):
    real_resolve = otm_lib._resolve_source_snapshot

    def fake_snapshot(canonical_id):
        if canonical_id == "OTM-INT-005":
            return {"refs": [{"source_id": "S01", "title": "Bad", "url": "javascript:alert(1)",
                               "status": "CITED", "trusted": False, "trust_reason": "not https"}],
                    "release": "26C", "primary_url": None, "primary_title": None,
                    "validation_status": "NOT_DOCUMENTED", "snapshot_hash": "x"}
        return real_resolve(canonical_id)  # every other scenario resolves normally

    monkeypatch.setattr(otm_lib, "_resolve_source_snapshot", fake_snapshot)
    with pytest.raises(otm_lib.InvalidScenarioLibraryContentError, match="OTM-INT-005"):
        await otm_lib.register_scenario_library(actor_id=1)


# ── Structural schema migration (old composite UNIQUE constraint) ─────────

async def _create_old_draft_schema(conn):
    """Recreates the EXACT original Packet 1C draft's otm_scenario_library_collections
    table — table-level UNIQUE(collection_key, content_hash), no
    rolled_back_by/at columns — the schema before any correction pass.
    Also turns ON foreign-key enforcement on this connection, matching
    init_db()'s own connection exactly (PRAGMA foreign_keys=ON is the very
    first statement in its executescript) — a prior version of the
    migration function was only caught destroying dependent rows via
    DROP TABLE's implicit CASCADE because a test connection with FK
    enforcement left at its SQLite default (off) never exercised that
    path. Without this, these tests would give false confidence."""
    await conn.execute("PRAGMA foreign_keys=ON")
    await conn.execute("DROP TABLE IF EXISTS otm_scenario_library_collections")
    await conn.execute("""
        CREATE TABLE otm_scenario_library_collections (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_key  TEXT    NOT NULL,
            content_hash    TEXT    NOT NULL,
            status          TEXT    NOT NULL DEFAULT 'REGISTERED',
            registered_by   INTEGER NOT NULL,
            registered_at   REAL    NOT NULL,
            UNIQUE(collection_key, content_hash)
        )
    """)
    await conn.commit()


async def test_migration_removes_old_composite_unique_constraint():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('otm_global_3pl_operations','old-hash','REGISTERED',1,0.0)"
        )
        await conn.commit()

        await _database._migrate_otm_scenario_library_collections_schema(conn)

        # old constraint gone: re-registering the SAME (key, hash) pair as a
        # second ROLLED_BACK-then-REGISTERED row must not raise IntegrityError
        await conn.execute(
            "UPDATE otm_scenario_library_collections SET status='ROLLED_BACK' WHERE collection_key='otm_global_3pl_operations'"
        )
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('otm_global_3pl_operations','old-hash','REGISTERED',1,0.0)"
        )
        await conn.commit()

        rows = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections")).fetchone()
        assert rows[0] == 2

        # partial unique index now exists and enforces "one REGISTERED at a time"
        idx_rows = await (await conn.execute("PRAGMA index_list('otm_scenario_library_collections')")).fetchall()
        assert any(r[1] == "idx_oslc_key_active" for r in idx_rows)


async def test_migration_preserves_ids_and_rollback_history():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','ROLLED_BACK',1,10.0)"
        )
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-b','REGISTERED',2,20.0)"
        )
        await conn.commit()
        before = await (await conn.execute(
            "SELECT id, collection_key, content_hash, status FROM otm_scenario_library_collections ORDER BY id"
        )).fetchall()

        await _database._migrate_otm_scenario_library_collections_schema(conn)

        after = await (await conn.execute(
            "SELECT id, collection_key, content_hash, status FROM otm_scenario_library_collections ORDER BY id"
        )).fetchall()
        assert [tuple(r) for r in before] == [tuple(r) for r in after]


async def test_migration_preserves_dependent_relationships():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','REGISTERED',1,10.0)"
        )
        await conn.commit()
        coll_id = (await (await conn.execute("SELECT id FROM otm_scenario_library_collections")).fetchone())[0]

    # Register real content elsewhere first so the scenario/step/overlay/
    # draft tables exist with the corrected schema, then attach dependent
    # rows to the OLD-schema collection's id before migrating.
    await _registered_collection()
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        # PRAGMA foreign_keys is per-connection, not persisted — this is a
        # FRESH connection from the one _create_old_draft_schema set it on
        # above, so it must be re-enabled here to match init_db()'s real
        # connection (which has it on for its entire executescript).
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute(
            "INSERT INTO otm_scenario_library_scenarios (collection_id, canonical_id, title, source_maturity, "
            "ai_functional_review_status, automation_design_classification) VALUES (?, 'OTM-X-001', 't', "
            "'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'AUTOMATION_DESIGN_CANDIDATE')",
            (coll_id,),
        )
        await conn.execute(
            "INSERT INTO otm_scenario_library_journey_steps (collection_id, step_order, step_label, scenario_ref, step_type) "
            "VALUES (?, 1, 'step', 'OTM-X-001', 'SCENARIO')",
            (coll_id,),
        )
        await conn.execute(
            "INSERT INTO otm_scenario_library_project_overlays (project_id, collection_id, overlay_json, updated_by, updated_at) "
            "VALUES (999, ?, '{}', 1, 0.0)",
            (coll_id,),
        )
        await conn.execute(
            "INSERT INTO otm_scenario_library_project_journey_drafts (project_id, collection_id, steps_json, is_customized, "
            "revision, created_by, created_at, updated_by, updated_at) VALUES (999, ?, '[]', 1, 1, 1, 0.0, 1, 0.0)",
            (coll_id,),
        )
        await conn.commit()

        await _database._migrate_otm_scenario_library_collections_schema(conn)

        scn = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_scenarios WHERE collection_id=?", (coll_id,)
        )).fetchone()
        steps = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_journey_steps WHERE collection_id=?", (coll_id,)
        )).fetchone()
        ov = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_project_overlays WHERE collection_id=?", (coll_id,)
        )).fetchone()
        dr = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_project_journey_drafts WHERE collection_id=?", (coll_id,)
        )).fetchone()
        assert scn[0] == 1
        assert steps[0] == 1
        assert ov[0] == 1
        assert dr[0] == 1

        # PRAGMA foreign_key_check must report zero violations post-migration
        fk_violations = await (await conn.execute("PRAGMA foreign_key_check")).fetchall()
        assert fk_violations == []


async def test_migration_fails_loudly_on_row_count_mismatch(monkeypatch):
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','REGISTERED',1,10.0)"
        )
        await conn.commit()

        real_execute = conn.execute
        call_count = {"n": 0}

        async def _sneaky_execute(sql, *a, **k):
            # Silently drop a row during the copy step to simulate a corrupt
            # migration — the function must detect this and refuse to swap.
            if "INSERT INTO otm_scenario_library_collections__migrated" in sql:
                call_count["n"] += 1
                return await real_execute(
                    "INSERT INTO otm_scenario_library_collections__migrated "
                    "(id, collection_key, content_hash, status, registered_by, registered_at, "
                    " rolled_back_by, rolled_back_at) SELECT id, collection_key, content_hash, status, "
                    "registered_by, registered_at, rolled_back_by, rolled_back_at FROM otm_scenario_library_collections "
                    "WHERE 1=0"  # copies zero rows instead of the real row
                )
            return await real_execute(sql, *a, **k)

        monkeypatch.setattr(conn, "execute", _sneaky_execute)
        with pytest.raises(RuntimeError, match="row-count mismatch"):
            await _database._migrate_otm_scenario_library_collections_schema(conn)

        monkeypatch.setattr(conn, "execute", real_execute)
        # old table left untouched — original row still there, un-migrated
        row = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections")).fetchone()
        assert row[0] == 1
        idx_rows = await (await conn.execute("PRAGMA index_list('otm_scenario_library_collections')")).fetchall()
        assert not any(r[1] == "idx_oslc_key_active" for r in idx_rows)


async def test_migration_fails_loudly_on_post_swap_dependent_mismatch(monkeypatch):
    """Injects a failure AFTER the swap (not during the pre-swap copy) —
    proves the real post-swap verification (not just the early copy check)
    actually runs and catches a mismatch, and that failure rolls back to
    the original schema rather than leaving the swap half-done."""
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','REGISTERED',1,10.0)"
        )
        await conn.commit()
        coll_id = (await (await conn.execute("SELECT id FROM otm_scenario_library_collections")).fetchone())[0]
        await conn.execute(
            "INSERT INTO otm_scenario_library_scenarios (collection_id, canonical_id, title, source_maturity, "
            "ai_functional_review_status, automation_design_classification) VALUES (?, 'OTM-X-001', 't', "
            "'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'AUTOMATION_DESIGN_CANDIDATE')",
            (coll_id,),
        )
        await conn.commit()

        real_execute = conn.execute

        async def _sneaky_execute(sql, *a, **k):
            # After the swap has happened (RENAME done), silently delete the
            # dependent row to simulate corruption the post-swap check must
            # catch — injected right after the index-creation step, before
            # this function's own verification queries run.
            if "CREATE UNIQUE INDEX IF NOT EXISTS idx_oslc_key_active" in sql:
                result = await real_execute(sql, *a, **k)
                await real_execute("DELETE FROM otm_scenario_library_scenarios WHERE collection_id=?", (coll_id,))
                return result
            return await real_execute(sql, *a, **k)

        monkeypatch.setattr(conn, "execute", _sneaky_execute)
        with pytest.raises(RuntimeError, match="row-count mismatch after swap"):
            await _database._migrate_otm_scenario_library_collections_schema(conn)

        monkeypatch.setattr(conn, "execute", real_execute)
        # rolled back: original table restored, dependent row restored too
        # (the DELETE was inside the same rolled-back transaction)
        row = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections")).fetchone()
        assert row[0] == 1
        scn = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_scenarios WHERE collection_id=?", (coll_id,)
        )).fetchone()
        assert scn[0] == 1
        # FK pragma restored to what _create_old_draft_schema set (ON)
        fk_state = await (await conn.execute("PRAGMA foreign_keys")).fetchone()
        assert fk_state[0] == 1


async def test_migration_fails_loudly_on_foreign_key_violation(monkeypatch):
    """Re-points an EXISTING dependent row's collection_id to a nonexistent
    id. Neither the row-count check nor the plain orphan-subset check
    (`ids_before - new_collection_ids`) catches this on its own — id 1
    (the row's ORIGINAL collection) is untouched and still resolves, so
    the orphan check sees nothing missing from `ids_before`. It is the new
    exact-equality check (`ids_after != ids_before`) that catches it,
    since the table's CURRENT referenced-id set silently changed to
    {999999} even though nothing was captured as missing from the old
    set."""
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','REGISTERED',1,10.0)"
        )
        await conn.commit()
        coll_id = (await (await conn.execute("SELECT id FROM otm_scenario_library_collections")).fetchone())[0]
        await conn.execute(
            "INSERT INTO otm_scenario_library_scenarios (collection_id, canonical_id, title, source_maturity, "
            "ai_functional_review_status, automation_design_classification) VALUES (?, 'OTM-X-001', 't', "
            "'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'AUTOMATION_DESIGN_CANDIDATE')",
            (coll_id,),
        )
        await conn.commit()

        real_execute = conn.execute

        async def _sneaky_execute(sql, *a, **k):
            if "CREATE UNIQUE INDEX IF NOT EXISTS idx_oslc_key_active" in sql:
                result = await real_execute(sql, *a, **k)
                await real_execute(
                    "UPDATE otm_scenario_library_scenarios SET collection_id=999999 WHERE canonical_id='OTM-X-001'"
                )
                return result
            return await real_execute(sql, *a, **k)

        monkeypatch.setattr(conn, "execute", _sneaky_execute)
        with pytest.raises(RuntimeError, match="referenced collection_id set"):
            await _database._migrate_otm_scenario_library_collections_schema(conn)

        monkeypatch.setattr(conn, "execute", real_execute)
        # rolled back cleanly: the re-point was inside the same rolled-back
        # transaction, so the original reference must be restored too
        orphan = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_scenarios WHERE collection_id=999999"
        )).fetchone()
        assert orphan[0] == 0
        original = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_scenarios WHERE collection_id=?", (coll_id,)
        )).fetchone()
        assert original[0] == 1
        row = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections")).fetchone()
        assert row[0] == 1


async def test_migration_fails_loudly_when_repointed_to_another_valid_collection(monkeypatch):
    """The precise blind spot the collection_id-SET equality check closes:
    a dependent row silently reassigned from one VALID collection to
    ANOTHER VALID collection. Row count is unchanged. No orphan (the new
    target id genuinely exists). No foreign-key violation (the new target
    is a real parent row — FK constraint is satisfied). Every check EXCEPT
    the new exact-equality check would pass this silently. Only comparing
    the full post-migration referenced-id SET against the captured
    pre-migration set catches a same-row reassignment like this."""
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','REGISTERED',1,10.0)"
        )
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-b','hash-b','ROLLED_BACK',1,20.0)"
        )
        await conn.commit()
        rows = await (await conn.execute(
            "SELECT id, collection_key FROM otm_scenario_library_collections ORDER BY id"
        )).fetchall()
        coll_a_id = next(r[0] for r in rows if r[1] == "key-a")
        coll_b_id = next(r[0] for r in rows if r[1] == "key-b")
        await conn.execute(
            "INSERT INTO otm_scenario_library_scenarios (collection_id, canonical_id, title, source_maturity, "
            "ai_functional_review_status, automation_design_classification) VALUES (?, 'OTM-X-001', 't', "
            "'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'AUTOMATION_DESIGN_CANDIDATE')",
            (coll_a_id,),
        )
        await conn.commit()

        real_execute = conn.execute

        async def _sneaky_execute(sql, *a, **k):
            if "CREATE UNIQUE INDEX IF NOT EXISTS idx_oslc_key_active" in sql:
                result = await real_execute(sql, *a, **k)
                # Re-point from collection A to collection B — BOTH are real,
                # valid, still-existing collections after the swap. No count
                # change, no orphan, no FK violation.
                await real_execute(
                    "UPDATE otm_scenario_library_scenarios SET collection_id=? WHERE canonical_id='OTM-X-001'",
                    (coll_b_id,),
                )
                return result
            return await real_execute(sql, *a, **k)

        monkeypatch.setattr(conn, "execute", _sneaky_execute)
        with pytest.raises(RuntimeError, match="referenced collection_id set"):
            await _database._migrate_otm_scenario_library_collections_schema(conn)

        monkeypatch.setattr(conn, "execute", real_execute)
        # rolled back cleanly: scenario row restored to collection A, not B
        on_a = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_scenarios WHERE collection_id=?", (coll_a_id,)
        )).fetchone()
        on_b = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_scenarios WHERE collection_id=?", (coll_b_id,)
        )).fetchone()
        assert on_a[0] == 1
        assert on_b[0] == 0
        row = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections")).fetchone()
        assert row[0] == 2


async def test_migration_restores_original_fk_pragma_on_success():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)  # sets foreign_keys=ON
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','REGISTERED',1,10.0)"
        )
        await conn.commit()
        await _database._migrate_otm_scenario_library_collections_schema(conn)
        fk_state = await (await conn.execute("PRAGMA foreign_keys")).fetchone()
        assert fk_state[0] == 1


async def test_migration_runs_correctly_with_foreign_keys_off():
    """The verification requirement to exercise this migration with
    PRAGMA foreign_keys both ON (the production/init_db() state, covered
    by every other migration test via _create_old_draft_schema) and OFF —
    the DROP TABLE cascade bug this migration guards against can only
    happen when FK enforcement is on, but the function must also behave
    correctly (and restore the pragma to OFF, not flip it ON) when called
    from a connection that never had it on in the first place."""
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("PRAGMA foreign_keys=OFF")
        await conn.execute("DROP TABLE IF EXISTS otm_scenario_library_collections")
        await conn.execute("""
            CREATE TABLE otm_scenario_library_collections (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                collection_key  TEXT    NOT NULL,
                content_hash    TEXT    NOT NULL,
                status          TEXT    NOT NULL DEFAULT 'REGISTERED',
                registered_by   INTEGER NOT NULL,
                registered_at   REAL    NOT NULL,
                UNIQUE(collection_key, content_hash)
            )
        """)
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
            "VALUES ('key-a','hash-a','REGISTERED',1,10.0)"
        )
        await conn.commit()

        await _database._migrate_otm_scenario_library_collections_schema(conn)

        fk_state = await (await conn.execute("PRAGMA foreign_keys")).fetchone()
        assert fk_state[0] == 0  # restored to OFF, not left ON
        row = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections")).fetchone()
        assert row[0] == 1
        idx_rows = await (await conn.execute("PRAGMA index_list('otm_scenario_library_collections')")).fetchall()
        assert any(r[1] == "idx_oslc_key_active" for r in idx_rows)


async def test_full_migration_upgrade_path_register_rollback_reregister():
    """The end-to-end proof: old-schema DB -> migration -> register -> roll
    back -> register the IDENTICAL content again -> exactly one active
    generation, rollback history retained."""
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_draft_schema(conn)
        await _database._migrate_otm_scenario_library_collections_schema(conn)

    first = await otm_lib.register_scenario_library(actor_id=1)
    await otm_lib.rollback_scenario_library(
        first["collection_key"], first["content_hash"], actor_id=1, confirm=True,
    )
    second = await otm_lib.register_scenario_library(actor_id=2)
    assert second["content_hash"] == first["content_hash"]
    assert second["id"] != first["id"]

    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        active = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_collections WHERE status='REGISTERED'"
        )).fetchone()
        assert active[0] == 1
        rolled_back = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_collections WHERE status='ROLLED_BACK'"
        )).fetchone()
        assert rolled_back[0] == 1


async def test_migration_is_a_noop_on_fresh_database():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _database._migrate_otm_scenario_library_collections_schema(conn)  # already-corrected schema — must not error
    result = await _registered_collection()
    assert result["status"] == "REGISTERED"


# ── Table-rename migration (old otm_pilot_* -> otm_scenario_library_*) ────

async def _create_old_pilot_named_tables(conn):
    """Recreates all 5 tables under their ORIGINAL otm_pilot_* names (the
    product's pre-rename internal identity) with real data in each, so the
    rename migration has something concrete to prove it preserves."""
    for tbl in ("otm_scenario_library_project_journey_drafts", "otm_scenario_library_project_overlays",
                "otm_scenario_library_journey_steps", "otm_scenario_library_scenarios",
                "otm_scenario_library_collections"):
        await conn.execute(f"DROP TABLE IF EXISTS {tbl}")
    await conn.execute("""
        CREATE TABLE otm_pilot_collections (
            id INTEGER PRIMARY KEY AUTOINCREMENT, collection_key TEXT NOT NULL, content_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'REGISTERED', registered_by INTEGER NOT NULL, registered_at REAL NOT NULL,
            rolled_back_by INTEGER, rolled_back_at REAL
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_collections (collection_key, content_hash, status, registered_by, registered_at) "
        "VALUES ('otm_dhl_pilot_28','hash-x','REGISTERED',1,10.0)"
    )
    await conn.execute("""
        CREATE TABLE otm_pilot_scenarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT, collection_id INTEGER NOT NULL, canonical_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '', source_maturity TEXT NOT NULL, ai_functional_review_status TEXT NOT NULL,
            automation_design_classification TEXT NOT NULL
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_scenarios (collection_id, canonical_id, title, source_maturity, "
        "ai_functional_review_status, automation_design_classification) VALUES (1, 'OTM-X-001', 't', "
        "'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'AUTOMATION_DESIGN_CANDIDATE')"
    )
    await conn.execute("""
        CREATE TABLE otm_pilot_journey_steps (
            id INTEGER PRIMARY KEY AUTOINCREMENT, collection_id INTEGER NOT NULL, step_order INTEGER NOT NULL,
            step_label TEXT NOT NULL, scenario_ref TEXT, step_type TEXT NOT NULL DEFAULT 'SCENARIO'
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_journey_steps (collection_id, step_order, step_label, scenario_ref, step_type) "
        "VALUES (1, 1, 'step', 'OTM-X-001', 'SCENARIO')"
    )
    await conn.execute("""
        CREATE TABLE otm_pilot_project_overlays (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, org_id INTEGER,
            collection_id INTEGER NOT NULL, overlay_json TEXT NOT NULL DEFAULT '{}',
            updated_by INTEGER NOT NULL, updated_at REAL NOT NULL
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_project_overlays (project_id, collection_id, overlay_json, updated_by, updated_at) "
        "VALUES (999, 1, '{}', 1, 0.0)"
    )
    await conn.execute("""
        CREATE TABLE otm_pilot_project_journey_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, org_id INTEGER,
            collection_id INTEGER NOT NULL, steps_json TEXT NOT NULL DEFAULT '[]',
            is_customized INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
            created_by INTEGER NOT NULL, created_at REAL NOT NULL, updated_by INTEGER NOT NULL, updated_at REAL NOT NULL
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_project_journey_drafts (project_id, collection_id, steps_json, is_customized, "
        "revision, created_by, created_at, updated_by, updated_at) VALUES (999, 1, '[]', 1, 3, 1, 0.0, 1, 0.0)"
    )
    await conn.commit()


async def test_table_rename_migration_preserves_all_data():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_pilot_named_tables(conn)
        await _database._rename_otm_scenario_library_tables_if_needed(conn)

        # old names gone
        for old in ("otm_pilot_collections", "otm_pilot_scenarios", "otm_pilot_journey_steps",
                    "otm_pilot_project_overlays", "otm_pilot_project_journey_drafts"):
            row = await (await conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (old,)
            )).fetchone()
            assert row is None, f"old table {old} should no longer exist"

        # new names present with the same data intact
        coll = await (await conn.execute(
            "SELECT collection_key, status FROM otm_scenario_library_collections"
        )).fetchone()
        assert tuple(coll) == ("otm_dhl_pilot_28", "REGISTERED")
        scn = await (await conn.execute("SELECT canonical_id FROM otm_scenario_library_scenarios")).fetchone()
        assert scn[0] == "OTM-X-001"
        step = await (await conn.execute("SELECT scenario_ref FROM otm_scenario_library_journey_steps")).fetchone()
        assert step[0] == "OTM-X-001"
        ov = await (await conn.execute("SELECT project_id FROM otm_scenario_library_project_overlays")).fetchone()
        assert ov[0] == 999
        draft = await (await conn.execute(
            "SELECT revision, is_customized FROM otm_scenario_library_project_journey_drafts"
        )).fetchone()
        assert tuple(draft) == (3, 1)  # revision preserved exactly, not reset


async def test_table_rename_migration_is_idempotent():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_pilot_named_tables(conn)
        await _database._rename_otm_scenario_library_tables_if_needed(conn)
        # second call: old names are gone, new names already exist — must be a clean no-op
        await _database._rename_otm_scenario_library_tables_if_needed(conn)
        coll_count = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections")).fetchone()
        assert coll_count[0] == 1  # not duplicated


async def test_table_rename_migration_noop_when_already_new_schema():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        # tables already exist under the new names (normal fixture state) — must not error or touch anything
        await _database._rename_otm_scenario_library_tables_if_needed(conn)
    result = await _registered_collection()
    assert result["status"] == "REGISTERED"


# ── collection_key data-value migration (old value -> new canonical value) ──

async def test_collection_key_value_migration_updates_all_rows_preserving_history():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_pilot_named_tables(conn)
        await _database._rename_otm_scenario_library_tables_if_needed(conn)
        # a second, ROLLED_BACK generation under the same old key — history must survive too
        await conn.execute(
            "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, "
            "registered_by, registered_at, rolled_back_by, rolled_back_at) "
            "VALUES ('otm_dhl_pilot_28','hash-y','ROLLED_BACK',1,5.0,1,6.0)"
        )
        await conn.commit()

        await _database._migrate_otm_scenario_library_collection_key_value(conn)

        rows = await (await conn.execute(
            "SELECT id, collection_key, status FROM otm_scenario_library_collections ORDER BY id"
        )).fetchall()
        rows = [tuple(r) for r in rows]
        assert rows == [
            (1, "otm_global_3pl_operations", "REGISTERED"),
            (2, "otm_global_3pl_operations", "ROLLED_BACK"),
        ]
        # dependent rows (keyed by collection_id, never collection_key) untouched
        scn = await (await conn.execute("SELECT canonical_id FROM otm_scenario_library_scenarios")).fetchone()
        assert scn[0] == "OTM-X-001"


async def test_collection_key_value_migration_is_idempotent():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_pilot_named_tables(conn)
        await _database._rename_otm_scenario_library_tables_if_needed(conn)
        await _database._migrate_otm_scenario_library_collection_key_value(conn)
        # second call: no row carries the old value anymore — must be a clean no-op
        await _database._migrate_otm_scenario_library_collection_key_value(conn)
        coll = await (await conn.execute(
            "SELECT collection_key FROM otm_scenario_library_collections"
        )).fetchone()
        assert coll[0] == "otm_global_3pl_operations"


async def test_collection_key_value_migration_noop_when_already_new_key():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        # normal fixture state already uses the new canonical key — must not error or touch anything
        await _database._migrate_otm_scenario_library_collection_key_value(conn)
    result = await _registered_collection()
    assert result["status"] == "REGISTERED"


# ── Stale foreign-key reference repair (post-rename otm_pilot_collections) ──

async def _create_old_pilot_named_tables_with_fk(conn):
    """Like _create_old_pilot_named_tables, but the scenarios/journey_steps
    tables carry a real `REFERENCES otm_pilot_collections(id)` clause,
    matching the actual production schema (core/database.py's
    executescript) — needed to reproduce the stale-FK-reference defect,
    which the simplified fixture tables (no FK clause at all) can't."""
    for tbl in ("otm_scenario_library_project_journey_drafts", "otm_scenario_library_project_overlays",
                "otm_scenario_library_journey_steps", "otm_scenario_library_scenarios",
                "otm_scenario_library_collections"):
        await conn.execute(f"DROP TABLE IF EXISTS {tbl}")
    await conn.execute("""
        CREATE TABLE otm_pilot_collections (
            id INTEGER PRIMARY KEY AUTOINCREMENT, collection_key TEXT NOT NULL, content_hash TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'REGISTERED', registered_by INTEGER NOT NULL, registered_at REAL NOT NULL,
            rolled_back_by INTEGER, rolled_back_at REAL
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_collections (collection_key, content_hash, status, registered_by, registered_at) "
        "VALUES ('otm_dhl_pilot_28','hash-x','REGISTERED',1,10.0)"
    )
    await conn.execute("""
        CREATE TABLE otm_pilot_scenarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_id INTEGER NOT NULL REFERENCES otm_pilot_collections(id) ON DELETE CASCADE,
            canonical_id TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', source_maturity TEXT NOT NULL,
            ai_functional_review_status TEXT NOT NULL, automation_design_classification TEXT NOT NULL
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_scenarios (collection_id, canonical_id, title, source_maturity, "
        "ai_functional_review_status, automation_design_classification) VALUES (1, 'OTM-X-001', 't', "
        "'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'AUTOMATION_DESIGN_CANDIDATE')"
    )
    await conn.execute("""
        CREATE TABLE otm_pilot_journey_steps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_id INTEGER NOT NULL REFERENCES otm_pilot_collections(id) ON DELETE CASCADE,
            step_order INTEGER NOT NULL, step_label TEXT NOT NULL, scenario_ref TEXT,
            step_type TEXT NOT NULL DEFAULT 'SCENARIO'
        )
    """)
    await conn.execute(
        "INSERT INTO otm_pilot_journey_steps (collection_id, step_order, step_label, scenario_ref, step_type) "
        "VALUES (1, 1, 'step', 'OTM-X-001', 'SCENARIO')"
    )
    await conn.execute("""
        CREATE TABLE otm_pilot_project_overlays (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, org_id INTEGER,
            collection_id INTEGER NOT NULL, overlay_json TEXT NOT NULL DEFAULT '{}',
            updated_by INTEGER NOT NULL, updated_at REAL NOT NULL
        )
    """)
    await conn.execute("""
        CREATE TABLE otm_pilot_project_journey_drafts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL, org_id INTEGER,
            collection_id INTEGER NOT NULL, steps_json TEXT NOT NULL DEFAULT '[]',
            is_customized INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 1,
            created_by INTEGER NOT NULL, created_at REAL NOT NULL, updated_by INTEGER NOT NULL, updated_at REAL NOT NULL
        )
    """)
    await conn.commit()


async def test_stale_fk_repair_fixes_insert_under_foreign_keys_on():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_pilot_named_tables_with_fk(conn)
        # Simulate the pre-fix rename defect directly: rename without
        # toggling legacy_alter_table, so the child tables keep a stale
        # `REFERENCES otm_pilot_collections` clause even after the parent
        # is renamed.
        # legacy_alter_table is pinned ON explicitly: whether a plain RENAME
        # rewrites child FK clauses depends on the SQLite build's compiled-in
        # default (ON in the build this defect was found on, OFF on SQLite
        # >= 3.26 builds such as the CI sandbox's 3.5x), and without the pin
        # the defect is simply not reproduced there.
        await conn.execute("PRAGMA legacy_alter_table=ON")
        await conn.execute("BEGIN")
        await conn.execute("ALTER TABLE otm_pilot_collections RENAME TO otm_scenario_library_collections")
        await conn.execute("ALTER TABLE otm_pilot_scenarios RENAME TO otm_scenario_library_scenarios")
        await conn.execute("ALTER TABLE otm_pilot_journey_steps RENAME TO otm_scenario_library_journey_steps")
        await conn.execute("ALTER TABLE otm_pilot_project_overlays RENAME TO otm_scenario_library_project_overlays")
        await conn.execute("ALTER TABLE otm_pilot_project_journey_drafts RENAME TO otm_scenario_library_project_journey_drafts")
        await conn.execute("COMMIT")
        await conn.execute("PRAGMA legacy_alter_table=OFF")

        sql_before = (await (await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='otm_scenario_library_scenarios'"
        )).fetchone())[0]
        assert "otm_pilot_collections" in sql_before  # confirms the defect is reproduced

        await _database._repair_otm_scenario_library_stale_fk_references(conn)

        sql_after = (await (await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='otm_scenario_library_scenarios'"
        )).fetchone())[0]
        assert "otm_pilot_collections" not in sql_after
        assert "otm_scenario_library_collections" in sql_after

        # data preserved exactly
        scn = await (await conn.execute(
            "SELECT collection_id, canonical_id, title FROM otm_scenario_library_scenarios"
        )).fetchone()
        assert tuple(scn) == (1, "OTM-X-001", "t")
        step = await (await conn.execute(
            "SELECT collection_id, scenario_ref FROM otm_scenario_library_journey_steps"
        )).fetchone()
        assert tuple(step) == (1, "OTM-X-001")

        # the actual defect this repairs: INSERT under foreign_keys=ON now succeeds
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute(
            "INSERT INTO otm_scenario_library_scenarios (collection_id, canonical_id, source_maturity, "
            "ai_functional_review_status, automation_design_classification) VALUES "
            "(1, 'OTM-X-002', 'SOURCE_VERIFIED', 'AI_FUNCTIONAL_REVIEWED', 'AUTOMATION_DESIGN_CANDIDATE')"
        )
        await conn.commit()
        fk_violations = await (await conn.execute("PRAGMA foreign_key_check")).fetchall()
        assert fk_violations == []


async def test_stale_fk_repair_is_idempotent():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_pilot_named_tables_with_fk(conn)
        # SQLite >= 3.26 rewrites child-table REFERENCES on RENAME unless legacy_alter_table is ON, which
        # hid the defect (and failed this test) on a current SQLite; legacy mode reproduces it on any version.
        await conn.execute("PRAGMA legacy_alter_table=ON")
        await conn.execute("BEGIN")
        await conn.execute("ALTER TABLE otm_pilot_collections RENAME TO otm_scenario_library_collections")
        await conn.execute("ALTER TABLE otm_pilot_scenarios RENAME TO otm_scenario_library_scenarios")
        await conn.execute("ALTER TABLE otm_pilot_journey_steps RENAME TO otm_scenario_library_journey_steps")
        await conn.execute("ALTER TABLE otm_pilot_project_overlays RENAME TO otm_scenario_library_project_overlays")
        await conn.execute("ALTER TABLE otm_pilot_project_journey_drafts RENAME TO otm_scenario_library_project_journey_drafts")
        await conn.execute("COMMIT")
        await conn.execute("PRAGMA legacy_alter_table=OFF")

        await _database._repair_otm_scenario_library_stale_fk_references(conn)
        await _database._repair_otm_scenario_library_stale_fk_references(conn)  # second call must be a clean no-op

        count = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_scenarios")).fetchone()
        assert count[0] == 1  # not duplicated


async def test_stale_fk_repair_noop_when_already_correct():
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        # normal fixture state — legacy_alter_table fix already applied — must not error or touch anything
        await _database._repair_otm_scenario_library_stale_fk_references(conn)
    result = await _registered_collection()
    assert result["status"] == "REGISTERED"


async def test_rename_migration_end_to_end_leaves_no_stale_fk_reference():
    """Full init_db()-ordering integration: rename then repair, run
    back-to-back as init_db() actually calls them, on a freshly-created
    old-schema database — proves the combination (not just each function
    alone) leaves a clean, insertable-under-foreign_keys=ON schema."""
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await _create_old_pilot_named_tables_with_fk(conn)
        await _database._rename_otm_scenario_library_tables_if_needed(conn)
        await _database._repair_otm_scenario_library_stale_fk_references(conn)

        sql = (await (await conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='otm_scenario_library_scenarios'"
        )).fetchone())[0]
        assert "otm_pilot_collections" not in sql

        await conn.execute("PRAGMA foreign_keys=ON")
        fk_violations = await (await conn.execute("PRAGMA foreign_key_check")).fetchall()
        assert fk_violations == []


# ── Idempotent + concurrency-safe registration ─────────────────────────────

async def test_registration_is_idempotent():
    first = await otm_lib.register_scenario_library(actor_id=1)
    second = await otm_lib.register_scenario_library(actor_id=1)
    assert first["id"] == second["id"]
    assert first["content_hash"] == second["content_hash"]
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        cur = await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections WHERE status='REGISTERED'")
        row = await cur.fetchone()
        assert row[0] == 1
        cur = await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_scenarios")
        row = await cur.fetchone()
        assert row[0] == 28


async def test_registration_conflict_on_changed_content(monkeypatch):
    await _registered_collection()
    monkeypatch.setattr(otm_lib, "compute_content_hash", lambda: "a-different-hash")
    with pytest.raises(otm_lib.ScenarioLibraryConflictError):
        await otm_lib.register_scenario_library(actor_id=1)


async def test_concurrent_registration_produces_exactly_one_collection():
    results = await asyncio.gather(
        otm_lib.register_scenario_library(actor_id=1),
        otm_lib.register_scenario_library(actor_id=2),
        return_exceptions=True,
    )
    for r in results:
        assert not isinstance(r, Exception), f"unhandled error: {r!r}"
    ids = {r["id"] for r in results}
    assert len(ids) == 1

    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        c = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_collections WHERE status='REGISTERED'")).fetchone()
        assert c[0] == 1
        c = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_scenarios")).fetchone()
        assert c[0] == 28
        c = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_journey_steps")).fetchone()
        assert c[0] == 10


async def test_registration_projects_all_scenarios_while_another_writer_commits(monkeypatch):
    from core.knowledge_graph import graph

    loop = asyncio.get_running_loop()
    write_attempted = asyncio.Event()
    list_scenarios = otm_lib.list_scenarios
    connect = graph._conn

    def traced_connection():
        conn = connect()

        def notify_project_write(statement):
            if statement.lstrip().startswith(("INSERT INTO kg_entities", "BEGIN IMMEDIATE")):
                loop.call_soon_threadsafe(write_attempted.set)

        conn.execute("PRAGMA busy_timeout=1500")
        conn.set_trace_callback(notify_project_write)
        return conn

    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as writer:
        async def hold_write_lock(collection_id):
            scenarios = await list_scenarios(collection_id)
            await writer.execute("BEGIN IMMEDIATE")
            monkeypatch.setattr(graph, "_conn", traced_connection)
            return scenarios

        async def commit_when_projection_starts():
            await asyncio.wait_for(write_attempted.wait(), timeout=5)
            await writer.commit()

        monkeypatch.setattr(otm_lib, "list_scenarios", hold_write_lock)
        collection, _ = await asyncio.gather(_registered_collection(), commit_when_projection_starts())
    assert await _projection_counts(collection["id"]) == (28, 28, 28)


async def _projection_counts(collection_id):
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        cursor = await conn.execute(
            "SELECT (SELECT COUNT(*) FROM kg_entities WHERE type='e2e_scenario'), "
            "(SELECT COUNT(*) FROM kg_edges WHERE relation='part_of' AND from_id IN "
            "(SELECT id FROM kg_entities WHERE type='e2e_scenario')), "
            "(SELECT COUNT(*) FROM otm_scenario_library_graph_projections WHERE collection_id=?)",
            (collection_id,),
        )
        return tuple(await cursor.fetchone())


async def test_cancelled_registration_leaves_no_partial_projection(monkeypatch):
    from core.knowledge_graph import ingestion

    loop = asyncio.get_running_loop()
    wrote_graph = asyncio.Event()
    worker_done = asyncio.Event()
    resume = threading.Event()
    submit = ingestion.submit_observations
    worker = otm_lib._project_graph_content

    def pause_after_first_observation(kg, batch):
        result = submit(kg, batch)
        if not resume.is_set():
            loop.call_soon_threadsafe(wrote_graph.set)
            assert resume.wait(timeout=5)
        return result

    def tracked_worker(*args):
        try:
            return worker(*args)
        finally:
            loop.call_soon_threadsafe(worker_done.set)

    monkeypatch.setattr(ingestion, "submit_observations", pause_after_first_observation)
    monkeypatch.setattr(otm_lib, "_project_graph_content", tracked_worker)
    task = asyncio.create_task(_registered_collection())
    try:
        await asyncio.wait_for(wrote_graph.wait(), timeout=5)
        collection = await otm_lib.get_scenario_library()
        assert await _projection_counts(collection["id"]) == (0, 0, 0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        resume.set()
        await asyncio.wait_for(worker_done.wait(), timeout=5)
    assert await _projection_counts(collection["id"]) == (28, 28, 28)
    assert (await _registered_collection())["id"] == collection["id"]
    assert await _projection_counts(collection["id"]) == (28, 28, 28)


@pytest.mark.parametrize("failure, error", [
    ("observation", "OTM scenario projection failed"),
    ("ledger", "injected ledger failure"),
])
async def test_projection_rolls_back_and_retry_repairs_registration(monkeypatch, failure, error):
    from core.knowledge_graph.graph import KGWriteError

    project = otm_lib.project_into_knowledge_graph

    async def skip_initial_projection(*_):
        return {}

    with monkeypatch.context() as m:
        m.setattr(otm_lib, "project_into_knowledge_graph", skip_initial_projection)
        collection = await _registered_collection()
    collection_id = collection["id"]

    if failure == "observation":
        add_edge = KnowledgeGraph.add_edge
        seen = 0

        def fail_second_edge(self, *args, **kwargs):
            nonlocal seen
            seen += 1
            if seen == 2:
                raise KGWriteError("injected edge failure")
            return add_edge(self, *args, **kwargs)

        with monkeypatch.context() as m:
            m.setattr(KnowledgeGraph, "add_edge", fail_second_edge)
            with pytest.raises(KGWriteError, match=error):
                await project(collection_id, 1)
    else:
        async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
            await conn.execute(
                "CREATE TRIGGER fail_projection BEFORE INSERT ON otm_scenario_library_graph_projections "
                "WHEN (SELECT COUNT(*) FROM otm_scenario_library_graph_projections) = 1 "
                "BEGIN SELECT RAISE(ABORT, 'injected ledger failure'); END"
            )
            await conn.commit()
        with pytest.raises(sqlite3.IntegrityError, match=error):
            await project(collection_id, 1)
        async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
            await conn.execute("DROP TRIGGER fail_projection")
            await conn.commit()

    assert await _projection_counts(collection_id) == (0, 0, 0)
    assert (await _registered_collection())["id"] == collection_id
    assert await _projection_counts(collection_id) == (28, 28, 28)
    entity_id = otm_lib._scenario_graph_identity_key(otm_lib.LIBRARY_SCENARIOS[0]["canonical_id"])
    entity = KnowledgeGraph().get_entity(entity_id)
    await _registered_collection()
    assert KnowledgeGraph().get_entity(entity_id) == entity


async def test_stale_projection_cannot_recreate_graph_after_rollback_and_reregistration(monkeypatch):
    loop = asyncio.get_running_loop()
    worker_started = asyncio.Event()
    resume = threading.Event()
    worker = otm_lib._project_graph_content

    def paused_worker(*args):
        loop.call_soon_threadsafe(worker_started.set)
        assert resume.wait(timeout=5)
        return worker(*args)

    monkeypatch.setattr(otm_lib, "_project_graph_content", paused_worker)
    first = asyncio.create_task(_registered_collection())
    try:
        await asyncio.wait_for(worker_started.wait(), timeout=5)
        old = await otm_lib.get_scenario_library()
        result = await otm_lib.rollback_scenario_library(
            old["collection_key"], old["content_hash"], actor_id=1, confirm=True,
        )
        assert result["status"] == "rolled_back"
        monkeypatch.setattr(otm_lib, "_project_graph_content", worker)
        new = await _registered_collection()
    finally:
        resume.set()
        await asyncio.wait_for(first, timeout=5)

    assert new["id"] != old["id"]
    assert await _projection_counts(old["id"]) == (28, 28, 0)
    assert await _projection_counts(new["id"]) == (28, 28, 28)
    result = await otm_lib.rollback_scenario_library(
        new["collection_key"], new["content_hash"], actor_id=1, confirm=True,
    )
    assert result["collection_id"] == new["id"]
    assert result["graph_entities_removed"] == 28
    assert await _projection_counts(new["id"]) == (0, 0, 0)


async def test_rollback_waits_for_inflight_projection_and_removes_its_writes(monkeypatch):
    from core.knowledge_graph import ingestion

    loop = asyncio.get_running_loop()
    wrote_graph = asyncio.Event()
    rollback_started = asyncio.Event()
    resume = threading.Event()
    submit = ingestion.submit_observations
    rollback_worker = otm_lib._rollback_collection

    def pause_first_observation(kg, batch):
        result = submit(kg, batch)
        if not resume.is_set():
            loop.call_soon_threadsafe(wrote_graph.set)
            assert resume.wait(timeout=5)
        return result

    def signal_rollback(*args):
        loop.call_soon_threadsafe(rollback_started.set)
        return rollback_worker(*args)

    monkeypatch.setattr(ingestion, "submit_observations", pause_first_observation)
    monkeypatch.setattr(otm_lib, "_rollback_collection", signal_rollback)
    registration = asyncio.create_task(_registered_collection())
    try:
        await asyncio.wait_for(wrote_graph.wait(), timeout=5)
        collection = await otm_lib.get_scenario_library()
        rollback = asyncio.create_task(otm_lib.rollback_scenario_library(
            collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
        ))
        await asyncio.wait_for(rollback_started.wait(), timeout=5)
        assert not rollback.done()
    finally:
        resume.set()
        await asyncio.wait_for(registration, timeout=5)
    assert (await asyncio.wait_for(rollback, timeout=5))["graph_entities_removed"] == 28
    assert await _projection_counts(collection["id"]) == (0, 0, 0)
    assert await otm_lib.get_scenario_library() is None


async def test_rollback_failure_restores_graph_ledger_and_collection_until_retry():
    collection = await _registered_collection()
    collection_id = collection["id"]
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "CREATE TRIGGER fail_rollback BEFORE UPDATE ON otm_scenario_library_collections "
            "BEGIN SELECT RAISE(ABORT, 'injected rollback failure'); END"
        )
        await conn.commit()

    async def rollback():
        return await otm_lib.rollback_scenario_library(
            collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected rollback failure"):
        await rollback()
    assert (await otm_lib.get_scenario_library())["id"] == collection_id
    assert await _projection_counts(collection_id) == (28, 28, 28)
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("DROP TRIGGER fail_rollback")
        await conn.commit()
    assert (await rollback())["graph_entities_removed"] == 28
    assert (await rollback())["status"] == "already_rolled_back"
    assert await _projection_counts(collection_id) == (0, 0, 0)


# ── Classification totals / journey composition (unchanged behavior) ──────

async def test_classification_totals_equal_28():
    await _registered_collection()
    full = await otm_lib.get_scenario_library()
    totals = full["classification_totals"]
    assert sum(totals.values()) == 28
    assert totals == otm_lib.EXPECTED_CLASSIFICATION_TOTALS


async def test_journey_has_nine_scenario_refs_plus_one_orchestration_link():
    scenario_steps = [s for s in otm_lib.LIBRARY_JOURNEY_STEPS if s["step_type"] == "SCENARIO"]
    link_steps = [s for s in otm_lib.LIBRARY_JOURNEY_STEPS if s["step_type"] == "ORCHESTRATION_ONLY"]
    assert len(scenario_steps) == 9
    assert len(link_steps) == 1
    assert link_steps[0]["scenario_ref"] is None


async def test_no_scenario_is_ever_executable_regardless_of_classification():
    await _registered_collection()
    full = await otm_lib.get_scenario_library()
    for s in full["scenarios"]:
        assert s["is_executable"] is False


async def test_no_run_route_exists_for_pilot_collection():
    from app import app
    paths = {r.path for r in app.routes}
    assert not any("otm-scenario-library" in p and ("execute" in p or "/run" in p) for p in paths)


# ── Controlled rollback + wrong-hash rejection ─────────────────────────────

async def test_rollback_requires_confirm():
    collection = await _registered_collection()
    with pytest.raises(otm_lib.InvalidScenarioLibraryContentError):
        await otm_lib.rollback_scenario_library(collection["collection_key"], collection["content_hash"], actor_id=1)


async def test_rollback_wrong_hash_is_not_found():
    collection = await _registered_collection()
    result = await otm_lib.rollback_scenario_library(
        collection["collection_key"], "not-the-real-hash", actor_id=1, confirm=True,
    )
    assert result["status"] == "not_found"
    still = await otm_lib.get_scenario_library()
    assert still is not None
    assert still["content_hash"] == collection["content_hash"]


async def test_rollback_removes_dependents_and_allows_reregistration():
    collection = await _registered_collection()
    await otm_lib.save_project_overlay(101, collection["id"], {"currency": "EUR"}, actor_id=1)
    await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-FIN-001", 0, actor_id=1)

    dependents = await otm_lib.inspect_scenario_library_dependents(
        collection["collection_key"], collection["content_hash"]
    )
    assert dependents["scenario_count"] == 28
    assert dependents["project_overlay_count"] == 1
    assert dependents["project_journey_draft_count"] == 1

    result = await otm_lib.rollback_scenario_library(
        collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
    )
    assert result["status"] == "rolled_back"

    assert await otm_lib.get_scenario_library() is None
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        c = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_scenarios WHERE collection_id=?",
                                        (collection["id"],))).fetchone()
        assert c[0] == 0
        c = await (await conn.execute("SELECT COUNT(*) c FROM otm_scenario_library_project_overlays WHERE collection_id=?",
                                        (collection["id"],))).fetchone()
        assert c[0] == 0

    fresh = await otm_lib.register_scenario_library(actor_id=2)
    assert fresh["status"] == "REGISTERED"
    assert fresh["id"] != collection["id"]


async def test_rollback_is_idempotent():
    collection = await _registered_collection()
    first = await otm_lib.rollback_scenario_library(
        collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
    )
    second = await otm_lib.rollback_scenario_library(
        collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
    )
    assert first["status"] == "rolled_back"
    assert second["status"] == "already_rolled_back"


async def test_rollback_never_touches_a_different_collection():
    collection_a = await otm_lib.register_scenario_library(actor_id=1, collection_key="otm_global_3pl_operations_a")
    collection_b = await otm_lib.register_scenario_library(actor_id=1, collection_key="otm_global_3pl_operations_b")
    await otm_lib.rollback_scenario_library(
        collection_a["collection_key"], collection_a["content_hash"], actor_id=1, confirm=True,
    )
    still_b = await otm_lib.get_scenario_library("otm_global_3pl_operations_b")
    assert still_b is not None
    assert still_b["id"] == collection_b["id"]


# ── PUT full replacement + value clearing ──────────────────────────────────

async def test_overlay_put_is_full_replacement_not_merge():
    collection = await _registered_collection()
    await otm_lib.save_project_overlay(101, collection["id"], {"currency": "EUR", "cost_type": "ACTUAL"}, actor_id=1)
    result = await otm_lib.save_project_overlay(101, collection["id"], {"currency": "USD"}, actor_id=1)
    assert result["overlay"] == {"currency": "USD"}
    fetched = await otm_lib.get_project_overlay(101, collection["id"])
    assert fetched["overlay"] == {"currency": "USD"}
    assert "cost_type" not in fetched["overlay"]


async def test_overlay_value_can_be_cleared():
    collection = await _registered_collection()
    await otm_lib.save_project_overlay(101, collection["id"], {"currency": "EUR"}, actor_id=1)
    await otm_lib.save_project_overlay(101, collection["id"], {}, actor_id=1)
    fetched = await otm_lib.get_project_overlay(101, collection["id"])
    assert fetched["overlay"] == {}
    assert fetched["missing_fields"] == sorted(otm_lib.ALLOWED_OVERLAY_FIELDS)


async def test_one_project_cannot_clear_another_projects_overlay():
    collection = await _registered_collection()
    await otm_lib.save_project_overlay(101, collection["id"], {"currency": "EUR"}, actor_id=1)
    await otm_lib.save_project_overlay(202, collection["id"], {}, actor_id=1)
    still_101 = await otm_lib.get_project_overlay(101, collection["id"])
    assert still_101["overlay"] == {"currency": "EUR"}


async def test_global_scenario_content_unchanged_after_overlay_edits():
    collection = await _registered_collection()
    before = await otm_lib.list_scenarios(collection["id"])
    await otm_lib.save_project_overlay(101, collection["id"], {"currency": "EUR"}, actor_id=1)
    await otm_lib.save_project_overlay(101, collection["id"], {}, actor_id=1)
    after = await otm_lib.list_scenarios(collection["id"])
    assert before == after


# ── Strict overlay validation — shared between HTTP model and service layer ─

def _validate_http(overlay):
    from app import OtmScenarioLibraryOverlayUpdate
    return OtmScenarioLibraryOverlayUpdate(overlay=overlay).overlay


async def test_overlay_validator_rejects_unknown_field():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        _validate_http({"not_a_real_field": "x"})
    with pytest.raises(otm_lib.OverlayValidationError):
        otm_lib.validate_overlay_strict({"not_a_real_field": "x"})


async def test_overlay_validator_rejects_nested_and_non_string_types():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        _validate_http({"currency": {"nested": True}})
    with pytest.raises(ValidationError):
        _validate_http({"currency": ["EUR"]})
    with pytest.raises(ValidationError):
        _validate_http({"currency": True})


async def test_overlay_validator_trims_whitespace():
    assert _validate_http({"cost_type": "  ACTUAL  "}) == {"cost_type": "ACTUAL"}


async def test_overlay_validator_enforces_max_value_length():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        _validate_http({"cost_type": "x" * 500})


async def test_overlay_validator_enforces_max_payload_size_by_utf8_bytes():
    from pydantic import ValidationError
    # Multi-byte characters: character count would stay under the cap while
    # the UTF-8 byte count exceeds it — proves len(value.encode('utf-8')) is
    # actually what's being measured, not len(value).
    multibyte_value = "€" * 190  # 190 chars, but 3 bytes each in UTF-8 = 570 bytes
    fields = list(otm_lib.ALLOWED_OVERLAY_FIELDS)[:8]  # 8 * 570 = 4560 bytes > 4000 cap
    huge = {f: multibyte_value for f in fields}
    with pytest.raises(ValidationError):
        _validate_http(huge)
    with pytest.raises(otm_lib.OverlayValidationError):
        otm_lib.validate_overlay_strict(huge)


async def test_overlay_validator_rejects_secret_shaped_values():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        _validate_http({"auth_profile": "Bearer abcdef1234567890"})
    with pytest.raises(ValidationError):
        _validate_http({"auth_profile": "sk-abcdefghijklmnop"})
    with pytest.raises(ValidationError):
        _validate_http({"source_system": "password: hunter2"})


async def test_overlay_validator_validates_currency_as_three_letter_code():
    from pydantic import ValidationError
    assert _validate_http({"currency": "eur"}) == {"currency": "EUR"}
    with pytest.raises(ValidationError):
        _validate_http({"currency": "EURO"})


async def test_overlay_validator_blank_or_none_clears():
    assert _validate_http({"currency": "EUR", "cost_type": "  ", "carrier_user": None}) == {"currency": "EUR"}


async def test_save_project_overlay_enforces_same_rules_as_http_model():
    """The core requirement of this correction: a DIRECT call to
    save_project_overlay() (bypassing the HTTP layer entirely) must be
    rejected by the exact same rules — proving the two are not
    independently-maintained copies that could drift."""
    collection = await _registered_collection()
    with pytest.raises(otm_lib.OverlayValidationError):
        await otm_lib.save_project_overlay(101, collection["id"], {"not_a_real_field": "x"}, actor_id=1)
    with pytest.raises(otm_lib.OverlayValidationError):
        await otm_lib.save_project_overlay(101, collection["id"], {"currency": "EURO"}, actor_id=1)
    with pytest.raises(otm_lib.OverlayValidationError):
        await otm_lib.save_project_overlay(101, collection["id"], {"auth_profile": "Bearer abc123456"}, actor_id=1)
    with pytest.raises(otm_lib.OverlayValidationError):
        await otm_lib.save_project_overlay(101, collection["id"], {"cost_type": "x" * 500}, actor_id=1)
    # a valid call still normalizes exactly like the HTTP model does
    saved = await otm_lib.save_project_overlay(101, collection["id"], {"currency": "eur"}, actor_id=1)
    assert saved["overlay"] == {"currency": "EUR"}


# ── Project-specific journey draft: add/remove/replace/reorder/reset ──────

async def test_journey_draft_defaults_to_baseline_uncustomized():
    collection = await _registered_collection()
    draft = await otm_lib.get_project_journey_draft(101, collection["id"])
    assert draft["is_customized"] is False
    assert draft["revision"] == 0
    assert [s["key"] for s in draft["steps"]] == [
        s["scenario_ref"] if s["step_type"] == "SCENARIO" else otm_lib.LINK_STEP_KEY
        for s in otm_lib.LIBRARY_JOURNEY_STEPS
    ]


async def test_journey_draft_add_scenario():
    collection = await _registered_collection()
    updated = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    assert updated["is_customized"] is True
    assert updated["revision"] == 1
    assert any(s["key"] == "OTM-EXE-002" for s in updated["steps"])
    assert len(updated["steps"]) == 11


async def test_journey_draft_add_rejects_unknown_scenario():
    collection = await _registered_collection()
    with pytest.raises(otm_lib.InvalidScenarioLibraryContentError):
        await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-NOT-REAL-999", 0, actor_id=1)


async def test_journey_draft_add_rejects_duplicate():
    collection = await _registered_collection()
    with pytest.raises(otm_lib.InvalidScenarioLibraryContentError):
        await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-INT-001", 0, actor_id=1)


async def test_journey_draft_remove_scenario():
    collection = await _registered_collection()
    updated = await otm_lib.remove_step_from_draft(101, collection["id"], "OTM-TND-003", 0, actor_id=1)
    assert not any(s["key"] == "OTM-TND-003" for s in updated["steps"])
    assert len(updated["steps"]) == 9
    assert updated["revision"] == 1


async def test_journey_draft_cannot_remove_orchestration_step():
    collection = await _registered_collection()
    with pytest.raises(otm_lib.InvalidScenarioLibraryContentError):
        await otm_lib.remove_step_from_draft(101, collection["id"], otm_lib.LINK_STEP_KEY, 0, actor_id=1)


async def test_journey_draft_replace_scenario():
    collection = await _registered_collection()
    updated = await otm_lib.replace_step_in_draft(101, collection["id"], "OTM-TND-003", "OTM-TND-005", 0, actor_id=1)
    keys = [s["key"] for s in updated["steps"]]
    assert "OTM-TND-003" not in keys
    assert "OTM-TND-005" in keys
    assert len(updated["steps"]) == 10


async def test_journey_draft_reorder():
    collection = await _registered_collection()
    current = await otm_lib.get_project_journey_draft(101, collection["id"])
    keys = [s["key"] for s in current["steps"]]
    new_order = list(reversed(keys))
    updated = await otm_lib.reorder_project_journey_draft(101, collection["id"], new_order, 0, actor_id=1)
    assert [s["key"] for s in updated["steps"]] == new_order


async def test_journey_draft_reorder_rejects_non_permutation():
    collection = await _registered_collection()
    with pytest.raises(otm_lib.InvalidScenarioLibraryContentError):
        await otm_lib.reorder_project_journey_draft(101, collection["id"], ["OTM-INT-001"], 0, actor_id=1)


async def test_journey_draft_reset_to_baseline():
    collection = await _registered_collection()
    added = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    assert added["revision"] == 1
    reset = await otm_lib.reset_project_journey_draft(101, collection["id"], added["revision"], actor_id=1)
    assert reset["is_customized"] is False
    # revision is monotonic — reset increments it, it never returns to 0
    # once a draft row has existed.
    assert reset["revision"] == 2
    assert len(reset["steps"]) == 10


async def test_journey_draft_does_not_leak_across_projects():
    collection = await _registered_collection()
    await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    other = await otm_lib.get_project_journey_draft(202, collection["id"])
    assert other["is_customized"] is False
    assert len(other["steps"]) == 10


async def test_global_journey_immutable_after_draft_edits():
    collection = await _registered_collection()
    before = await otm_lib.get_global_journey(collection["id"])
    added = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    current = await otm_lib.get_project_journey_draft(101, collection["id"])
    await otm_lib.reorder_project_journey_draft(
        101, collection["id"], list(reversed([s["key"] for s in current["steps"]])),
        current["revision"], actor_id=1,
    )
    after = await otm_lib.get_global_journey(collection["id"])
    assert before == after


# ── Revision-based optimistic concurrency ─────────────────────────────────

async def test_stale_revision_rejected_with_dedicated_exception():
    collection = await _registered_collection()
    await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)  # -> revision 1
    with pytest.raises(otm_lib.DraftRevisionConflictError):
        # caller still thinks it's revision 0 — stale
        await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-FIN-001", 0, actor_id=1)


async def test_two_edits_same_revision_one_wins_one_conflicts():
    collection = await _registered_collection()
    results = await asyncio.gather(
        otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1),
        otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-FIN-001", 0, actor_id=2),
        return_exceptions=True,
    )
    successes = [r for r in results if not isinstance(r, Exception)]
    conflicts = [r for r in results if isinstance(r, otm_lib.DraftRevisionConflictError)]
    assert len(successes) == 1
    assert len(conflicts) == 1

    final = await otm_lib.get_project_journey_draft(101, collection["id"])
    assert final["revision"] == 1
    assert len(final["steps"]) == 11  # exactly one scenario added, never both, never zero


async def test_no_successful_change_is_silently_lost():
    collection = await _registered_collection()
    added = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    assert added["revision"] == 1
    assert any(s["key"] == "OTM-EXE-002" for s in added["steps"])
    reread = await otm_lib.get_project_journey_draft(101, collection["id"])
    assert reread["steps"] == added["steps"]  # the successful write is exactly what a fresh read returns


async def test_revision_increases_exactly_once_per_successful_mutation():
    collection = await _registered_collection()
    r1 = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    assert r1["revision"] == 1
    r2 = await otm_lib.remove_step_from_draft(101, collection["id"], "OTM-EXE-002", r1["revision"], actor_id=1)
    assert r2["revision"] == 2
    r3 = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-FIN-001", r2["revision"], actor_id=1)
    assert r3["revision"] == 3


async def test_reset_participates_in_revision_checking():
    collection = await _registered_collection()
    added = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    # stale reset (still believes revision 0) must conflict, not silently reset
    with pytest.raises(otm_lib.DraftRevisionConflictError):
        await otm_lib.reset_project_journey_draft(101, collection["id"], 0, actor_id=1)
    # correct revision succeeds and increments — never returns to 0
    reset = await otm_lib.reset_project_journey_draft(101, collection["id"], added["revision"], actor_id=1)
    assert reset["is_customized"] is False
    assert reset["revision"] == 2


async def test_reset_at_true_baseline_with_revision_zero_is_a_noop():
    collection = await _registered_collection()
    reset = await otm_lib.reset_project_journey_draft(101, collection["id"], 0, actor_id=1)
    assert reset["is_customized"] is False
    assert reset["revision"] == 0


async def test_reset_with_current_revision_increments_exactly_once():
    collection = await _registered_collection()
    added = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    assert added["revision"] == 1
    reset1 = await otm_lib.reset_project_journey_draft(101, collection["id"], 1, actor_id=1)
    assert reset1["revision"] == 2
    assert reset1["is_customized"] is False


async def test_reset_with_stale_revision_returns_conflict():
    collection = await _registered_collection()
    added = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    await otm_lib.reset_project_journey_draft(101, collection["id"], added["revision"], actor_id=1)  # -> revision 2
    with pytest.raises(otm_lib.DraftRevisionConflictError):
        # caller still believes revision 1 (pre-reset) — stale
        await otm_lib.reset_project_journey_draft(101, collection["id"], added["revision"], actor_id=1)


async def test_repeated_reset_with_current_revision_stays_monotonic():
    """Resetting an already-baseline draft (content unchanged) still counts
    as a successful mutation and still increments revision — it is never
    treated as a no-op merely because the resulting content is identical
    to what was already there."""
    collection = await _registered_collection()
    added = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    reset1 = await otm_lib.reset_project_journey_draft(101, collection["id"], added["revision"], actor_id=1)
    assert reset1["revision"] == 2
    reset2 = await otm_lib.reset_project_journey_draft(101, collection["id"], reset1["revision"], actor_id=1)
    assert reset2["revision"] == 3
    assert reset2["is_customized"] is False
    assert reset2["steps"] == reset1["steps"]  # content is stable, revision still advanced


async def test_aba_scenario_client_a_stale_after_client_b_add_then_reset():
    """The full ABA regression: client A reads revision 0. Client B adds a
    scenario (revision 1), then resets (revision 2, is_customized=False —
    the content is now IDENTICAL to what client A originally read at
    revision 0, but the token has still moved). Client A, still holding
    its stale revision 0, must be rejected — proving the token alone (not
    a content comparison) is what guards against the lost-update/ABA
    problem: content matching stale content must never be mistaken for
    "nothing changed"."""
    collection = await _registered_collection()

    # Client A reads.
    client_a_view = await otm_lib.get_project_journey_draft(101, collection["id"])
    assert client_a_view["revision"] == 0

    # Client B adds, then resets.
    client_b_add = await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=2)
    assert client_b_add["revision"] == 1
    client_b_reset = await otm_lib.reset_project_journey_draft(101, collection["id"], 1, actor_id=2)
    assert client_b_reset["revision"] == 2
    assert client_b_reset["is_customized"] is False

    # Client A, still on stale revision 0, attempts a mutation.
    with pytest.raises(otm_lib.DraftRevisionConflictError):
        await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-FIN-001", client_a_view["revision"], actor_id=1)

    # No change was lost: the draft is exactly what client B's reset left it as.
    final = await otm_lib.get_project_journey_draft(101, collection["id"])
    assert final["revision"] == 2
    assert final["is_customized"] is False
    assert final["steps"] == client_b_reset["steps"]


async def test_global_journey_and_scenarios_unchanged_by_concurrent_edits():
    collection = await _registered_collection()
    before_journey = await otm_lib.get_global_journey(collection["id"])
    before_scenarios = await otm_lib.list_scenarios(collection["id"])
    await asyncio.gather(
        otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1),
        otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-FIN-001", 0, actor_id=2),
        return_exceptions=True,
    )
    after_journey = await otm_lib.get_global_journey(collection["id"])
    after_scenarios = await otm_lib.list_scenarios(collection["id"])
    assert before_journey == after_journey
    assert before_scenarios == after_scenarios


# ── Design references remain excluded from normal retrieval ──────────────

async def test_design_reference_content_still_excluded_from_normal_retrieval():
    await _registered_collection()
    assert search_test_cases_sync("Transportation Management", "synthetic seed case") == []
    assert get_full_tc_by_name_sync("OTM-INT-001 — synthetic seed case") is None
    assert find_tests_by_feature_tags_sync("Transportation Management", []) == []


# ── Full tenant-isolation: real users, projects, organizations ───────────

async def test_project_owner_can_read_and_update_own_overlay_and_draft():
    collection = await _registered_collection()
    owner = await _make_user("owner1@test.com")
    project = await _make_project(owner["id"], "Owner Project")

    saved = await otm_lib.save_project_overlay(project["id"], collection["id"], {"currency": "EUR"}, owner["id"])
    assert saved["overlay"] == {"currency": "EUR"}
    added = await otm_lib.add_scenario_to_draft(project["id"], collection["id"], "OTM-EXE-002", 0, owner["id"])
    assert added["is_customized"] is True


async def test_another_user_cannot_read_or_update_via_route_ownership_check():
    owner = await _make_user("owner2@test.com")
    stranger = await _make_user("stranger2@test.com")
    project = await _make_project(owner["id"], "Owner Project 2")

    owner_write_check = await _database.get_project(project["id"], owner["id"])
    stranger_write_check = await _database.get_project(project["id"], stranger["id"])
    assert owner_write_check is not None
    assert stranger_write_check is None

    stranger_read_check = await _database.get_project_for_user(project["id"], stranger)
    assert stranger_read_check is None


async def test_same_org_admin_without_membership_cannot_view_or_edit():
    """G1-1 Step 3 — same-org org_admin access alone no longer grants
    read visibility either; explicit project membership is required (see
    CLAUDE.md's Tenant-Scope Enforcement section)."""
    org_id = await _make_org("Acme")
    owner = await _make_user("owner3@test.com", org_id=org_id)
    org_admin = await _make_user("orgadmin3@test.com", role="org_admin", org_id=org_id)
    project = await _make_project(owner["id"], "Org Project", org_id=org_id)

    view_check = await _database.get_project_for_user(project["id"], org_admin)
    assert view_check is None

    edit_check = await _database.get_project(project["id"], org_admin["id"])
    assert edit_check is None
    assert otm_lib.ORG_ADMIN_CAN_EDIT_PROJECT_OVERLAY is False


async def test_same_org_admin_with_membership_can_view_but_not_edit_by_policy():
    org_id = await _make_org("Acme2")
    owner = await _make_user("owner3b@test.com", org_id=org_id)
    org_admin = await _make_user("orgadmin3b@test.com", role="org_admin", org_id=org_id)
    project = await _make_project(owner["id"], "Org Project 2", org_id=org_id)
    await _database.add_project_member(project["id"], org_admin["id"])

    view_check = await _database.get_project_for_user(project["id"], org_admin)
    assert view_check is not None

    edit_check = await _database.get_project(project["id"], org_admin["id"])
    assert edit_check is None
    assert otm_lib.ORG_ADMIN_CAN_EDIT_PROJECT_OVERLAY is False


async def test_cross_organization_admin_cannot_access():
    org_a = await _make_org("Org A")
    org_b = await _make_org("Org B")
    owner = await _make_user("ownerA@test.com", org_id=org_a)
    admin_b = await _make_user("adminB@test.com", role="org_admin", org_id=org_b)
    project = await _make_project(owner["id"], "Org A Project", org_id=org_a)

    view_check = await _database.get_project_for_user(project["id"], admin_b)
    assert view_check is None
    edit_check = await _database.get_project(project["id"], admin_b["id"])
    assert edit_check is None


async def test_super_admin_can_view_any_project():
    owner = await _make_user("owner4@test.com")
    super_admin = await _make_user("super4@test.com", role="super_admin")
    project = await _make_project(owner["id"], "Owner Project 4")

    view_check = await _database.get_project_for_user(project["id"], super_admin)
    assert view_check is not None


async def test_project_draft_changes_do_not_leak_across_real_users():
    collection = await _registered_collection()
    owner = await _make_user("owner5@test.com")
    other = await _make_user("other5@test.com")
    project_a = await _make_project(owner["id"], "Project A")
    project_b = await _make_project(other["id"], "Project B")

    await otm_lib.add_scenario_to_draft(project_a["id"], collection["id"], "OTM-EXE-002", 0, owner["id"])
    draft_b = await otm_lib.get_project_journey_draft(project_b["id"], collection["id"])
    assert draft_b["is_customized"] is False


# ── Audit records ──────────────────────────────────────────────────────────

async def test_registration_creates_audit_record():
    from core.audit import get_audit_log
    collection = await _registered_collection()
    entries = await get_audit_log(resource_id=str(collection["id"]), limit=50)
    events = [e["event"] for e in entries]
    assert "otm_scenario_library_registered" in events


async def test_overlay_save_creates_audit_record():
    from core.audit import get_audit_log
    collection = await _registered_collection()
    await otm_lib.save_project_overlay(501, collection["id"], {"currency": "EUR"}, actor_id=1)
    entries = await get_audit_log(resource_id=str(collection["id"]), limit=50)
    events = [e["event"] for e in entries]
    assert "otm_scenario_library_overlay_saved" in events


async def test_journey_draft_save_creates_audit_record():
    from core.audit import get_audit_log
    collection = await _registered_collection()
    await otm_lib.add_scenario_to_draft(101, collection["id"], "OTM-EXE-002", 0, actor_id=1)
    entries = await get_audit_log(resource_id=str(collection["id"]), limit=50)
    events = [e["event"] for e in entries]
    assert "otm_scenario_library_journey_draft_saved" in events


async def test_rollback_creates_audit_record():
    from core.audit import get_audit_log
    collection = await _registered_collection()
    await otm_lib.rollback_scenario_library(
        collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
    )
    entries = await get_audit_log(resource_id=str(collection["id"]), limit=50)
    events = [e["event"] for e in entries]
    assert "otm_scenario_library_rolled_back" in events


# ── Knowledge Graph integration ───────────────────────────────────────────
# All isolated: kg_entities/kg_edges live in the same monkeypatched
# DB_PATH as everything else in this file; SUBDIR_TG is monkeypatched to a
# tmp directory (see _isolated_env), so no test here ever touches the real
# knowledge_base/test_generation/ corpus or data/portal.db.

def _seed_tm_kb_file(tg_dir, kb_id, n_cases, eligible):
    """Writes one real KB test_generation JSON file for Transportation
    Management (the same file shape core/knowledge_graph/graph.py::
    seed_from_kb_entry expects) plus its kb_tc_index rows, with
    eligibility_status either 'ELIGIBLE' or 'QUARANTINED' — the exact
    governance signal _eligible_transportation_management_kb_entries()
    queries, so these tests exercise the real inclusion/exclusion logic
    rather than a parallel one."""
    test_cases = [
        # tc_id must NOT share its first 8 characters across cases —
        # seed_from_kb_entry's deterministic entity_id is
        # f"tc_{kb_id[:8]}_{tc_id[:8]}", so an identical first-8-chars
        # prefix collapses every case in this fixture into one graph
        # entity. "TC{i:02d}" leads so each case gets a distinct prefix.
        {"tc_id": f"TC{i:02d}-{kb_id[:8]}", "tc_name": f"{kb_id[:8]} case {i}", "test_type": "Positive"}
        for i in range(n_cases)
    ]
    entry = {
        "kb_id": kb_id, "entry_type": "test_generation",
        "meta": {"module": "Transportation Management", "oracle_release": "26C"},
        "test_cases": test_cases,
    }
    path = tg_dir / f"kb_{kb_id[:8]}_Transportation_Management_26C.json"
    path.write_text(json.dumps(entry))

    conn = _dr._conn()
    try:
        for tc in test_cases:
            conn.execute(
                "INSERT INTO kb_tc_index (kb_entry_id, module, release, tc_name, source_filename, "
                "eligibility_status, content_class, created_at) VALUES (?,?,?,?,?,?,?,0)",
                (kb_id, "Transportation Management", "26C", tc["tc_name"], path.name,
                 "ELIGIBLE" if eligible else "QUARANTINED", "CLASSIC_CONFIRMED"),
            )
        conn.commit()
    finally:
        conn.close()
    return entry


@pytest.fixture()
def tg_dir(tmp_path):
    d = tmp_path / "kb" / "test_generation"
    d.mkdir(parents=True, exist_ok=True)
    return d


async def test_module_appears_through_same_coverage_response_as_other_modules(monkeypatch, tg_dir):
    _seed_tm_kb_file(tg_dir, "88888888-aaaa-bbbb-cccc-000000000001", 3, eligible=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    await _registered_collection()

    kg = KnowledgeGraph()
    coverage = kg.get_module_coverage()
    tm_rows = [r for r in coverage if r["name"] == "Transportation Management"]
    other_rows = [r for r in coverage if r["name"] != "Transportation Management"]
    assert len(tm_rows) == 1  # exactly one module entity, found through the SAME query as every other module
    # get_module_coverage() is one unfiltered query across every module — TM
    # rides the exact same response shape/mechanism as whatever else is present.
    assert isinstance(other_rows, list)


async def test_module_pillar_is_supply_chain_management(monkeypatch, tg_dir):
    _seed_tm_kb_file(tg_dir, "88888888-aaaa-bbbb-cccc-000000000002", 1, eligible=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    await _registered_collection()

    kg = KnowledgeGraph()
    mod = kg.find_entities(EntityType.MODULE, name_contains="Transportation Management")
    assert len(mod) == 1
    assert mod[0]["props"]["pillar"] == "SCM"


async def test_reviewed_test_case_coverage_matches_governed_fixture(monkeypatch, tg_dir):
    _seed_tm_kb_file(tg_dir, "88888888-aaaa-bbbb-cccc-000000000003", 5, eligible=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    await _registered_collection()

    kg = KnowledgeGraph()
    coverage = kg.get_module_coverage()
    tm_row = next(r for r in coverage if r["name"] == "Transportation Management")
    assert tm_row["tc_count"] == 5  # exactly the governed-eligible fixture count


async def _seed_tm_kb_file_with_colliding_tc_ids(tg_dir, kb_id, n_cases):
    """Reproduces the exact real-world KB tc_id convention
    (`{kb_id[:8]}-00N`) that collided in the live database: every test
    case's tc_id shares its first 8 characters with kb_id, so
    seed_from_kb_entry()'s legacy entity_id formula
    (`tc_{kb_id[:8]}_{tc_id[:8]}`) collapses them onto ONE entity id. Used
    to prove project_into_knowledge_graph()'s already-projected skip check
    (added after this exact defect was found live) prevents the spurious
    duplicate rather than to exercise seed_from_kb_entry's own collision,
    which is a separate, pre-existing, out-of-scope bug in shared
    core/knowledge_graph/graph.py code."""
    test_cases = [
        {"tc_id": f"{kb_id[:8]}-{i:03d}", "tc_name": f"{kb_id[:8]} case {i}", "test_type": "Positive"}
        for i in range(1, n_cases + 1)
    ]
    entry = {
        "kb_id": kb_id, "entry_type": "test_generation",
        "meta": {"module": "Transportation Management", "oracle_release": "26C"},
        "test_cases": test_cases,
    }
    path = tg_dir / f"kb_{kb_id[:8]}_Transportation_Management_26C.json"
    path.write_text(json.dumps(entry))

    conn = _dr._conn()
    try:
        for tc in test_cases:
            conn.execute(
                "INSERT INTO kb_tc_index (kb_entry_id, module, release, tc_name, source_filename, "
                "eligibility_status, content_class, created_at) VALUES (?,?,?,?,?,?,?,0)",
                (kb_id, "Transportation Management", "26C", tc["tc_name"], path.name,
                 "ELIGIBLE", "CLASSIC_CONFIRMED"),
            )
        conn.commit()
    finally:
        conn.close()
    return entry


async def test_pre_existing_graph_entries_are_not_duplicated_by_colliding_tc_ids(monkeypatch, tg_dir):
    """Regression test for a real bug found and fixed while verifying this
    packet's "exactly 88" requirement against the live database:
    project_into_knowledge_graph() calling seed_from_kb_entry() for a KB
    file whose test cases were already correctly present in the graph (via
    an earlier ingestion using real, unique entity ids) added ONE spurious
    duplicate per file, because seed_from_kb_entry's entity_id collapses
    every test case in a `{kb_id[:8]}-00N`-style file onto a single id.
    Simulates "already present" by seeding one real TEST_CASE entity +
    module edge directly (as an earlier/different ingestion path would
    have), then proves registration does not add a second, colliding one."""
    kb_id = "88888888-aaaa-bbbb-cccc-000000000010"
    await _seed_tm_kb_file_with_colliding_tc_ids(tg_dir, kb_id, 3)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)

    kg = KnowledgeGraph()
    module_eid = kg.find_or_create(EntityType.MODULE, "Transportation Management", {"pillar": "SCM"})
    # Pre-seed as a prior, unrelated ingestion pipeline would: real unique
    # entity ids, NOT the colliding tc_{kb_id[:8]}_{tc_id[:8]} scheme.
    for i in range(1, 4):
        tc_eid = kg.add_entity(
            EntityType.TEST_CASE, f"{kb_id[:8]} case {i}",
            {"module": "Transportation Management", "kb_entry_id": kb_id, "tc_id": f"{kb_id[:8]}-{i:03d}"},
        )
        kg.add_edge(tc_eid, module_eid, Relation.BELONGS_TO)

    await _registered_collection()

    coverage = kg.get_module_coverage()
    tm_row = next(r for r in coverage if r["name"] == "Transportation Management")
    assert tm_row["tc_count"] == 3  # not 4 — no spurious collided duplicate added
    spurious = kg.get_entity(f"tc_{kb_id[:8]}_{kb_id[:8]}")
    assert spurious is None


async def test_quarantined_cases_do_not_affect_coverage(monkeypatch, tg_dir):
    _seed_tm_kb_file(tg_dir, "88888888-aaaa-bbbb-cccc-000000000004", 4, eligible=True)
    _seed_tm_kb_file(tg_dir, "99999999-aaaa-bbbb-cccc-000000000099", 7, eligible=False)  # quarantined
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    await _registered_collection()

    kg = KnowledgeGraph()
    coverage = kg.get_module_coverage()
    tm_row = next(r for r in coverage if r["name"] == "Transportation Management")
    assert tm_row["tc_count"] == 4  # the 7 quarantined cases never counted


async def test_design_reference_cases_do_not_affect_coverage(monkeypatch, tg_dir):
    # _isolated_env already seeds 28 design-reference rows (content_class=
    # 'DESIGN_REFERENCE') for every scenario canonical_id — none of those
    # are eligible KB test_generation entries, so they must contribute 0.
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    await _registered_collection()

    kg = KnowledgeGraph()
    coverage = kg.get_module_coverage()
    tm_row = next((r for r in coverage if r["name"] == "Transportation Management"), None)
    # No eligible KB file was seeded in this test — only design-reference
    # rows and 28 (non-test_case) scenario entities exist, so coverage is 0.
    assert tm_row is None or tm_row["tc_count"] == 0


async def test_all_28_scenarios_resolve_to_transportation_management_module():
    await _registered_collection()
    kg = KnowledgeGraph()
    mod = kg.find_entities(EntityType.MODULE, name_contains="Transportation Management")[0]

    for s in otm_lib.LIBRARY_SCENARIOS:
        eid = otm_lib._scenario_graph_identity_key(s["canonical_id"])
        entity = kg.get_entity(eid)
        assert entity is not None, f"{s['canonical_id']} missing from graph"

    from core.knowledge_graph.graph import _conn as _kgc
    conn = _kgc()
    try:
        for s in otm_lib.LIBRARY_SCENARIOS:
            eid = otm_lib._scenario_graph_identity_key(s["canonical_id"])
            row = conn.execute(
                "SELECT 1 FROM kg_edges WHERE from_id=? AND to_id=? AND relation='part_of'",
                (eid, mod["id"]),
            ).fetchone()
            assert row is not None, f"{s['canonical_id']} has no PART_OF edge to the module"
    finally:
        conn.close()


async def test_scenarios_remain_design_stage_and_not_executable():
    await _registered_collection()
    kg = KnowledgeGraph()
    for s in otm_lib.LIBRARY_SCENARIOS:
        entity = kg.get_entity(otm_lib._scenario_graph_identity_key(s["canonical_id"]))
        assert entity["props"]["graph_maturity"] == "DESIGN_STAGE"
        assert entity["props"]["graph_execution_status"] == "NOT_EXECUTABLE"
        assert entity["props"]["executable"] is False


async def test_scenarios_do_not_inflate_reviewed_test_case_coverage(monkeypatch, tg_dir):
    _seed_tm_kb_file(tg_dir, "88888888-aaaa-bbbb-cccc-000000000005", 6, eligible=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    await _registered_collection()

    kg = KnowledgeGraph()
    coverage = kg.get_module_coverage()
    tm_row = next(r for r in coverage if r["name"] == "Transportation Management")
    # 6 real test cases + 28 scenarios projected, but scenarios are
    # E2E_SCENARIO entities, not TEST_CASE — coverage must still read 6.
    assert tm_row["tc_count"] == 6


async def test_reregistration_and_retry_are_idempotent_in_graph(monkeypatch, tg_dir):
    _seed_tm_kb_file(tg_dir, "88888888-aaaa-bbbb-cccc-000000000006", 3, eligible=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    collection = await _registered_collection()

    # Simulate graph content left behind by the earlier split commit.
    entity_id = otm_lib._scenario_graph_identity_key(otm_lib.LIBRARY_SCENARIOS[0]["canonical_id"])
    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("DELETE FROM otm_scenario_library_graph_projections WHERE entity_id=?", (entity_id,))
        await conn.commit()

    # Re-run the projection directly (simulating a retry) — must not duplicate.
    await otm_lib.project_into_knowledge_graph(collection["id"], actor_id=1)
    await otm_lib.project_into_knowledge_graph(collection["id"], actor_id=1)

    kg = KnowledgeGraph()
    coverage = kg.get_module_coverage()
    tm_row = next(r for r in coverage if r["name"] == "Transportation Management")
    assert tm_row["tc_count"] == 3  # not 6 or 9

    from core.knowledge_graph.graph import _conn as _kgc
    conn = _kgc()
    try:
        scenario_count = conn.execute("SELECT COUNT(*) c FROM kg_entities WHERE type='e2e_scenario'").fetchone()["c"]
    finally:
        conn.close()
    assert scenario_count == 28  # not 56
    assert await _projection_counts(collection["id"]) == (28, 28, 28)


async def test_rollback_removes_only_collection_owned_scenario_projections():
    collection = await _registered_collection()
    kg = KnowledgeGraph()
    mod_before = kg.find_entities(EntityType.MODULE, name_contains="Transportation Management")
    assert len(mod_before) == 1

    await otm_lib.rollback_scenario_library(
        collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
    )

    from core.knowledge_graph.graph import _conn as _kgc
    conn = _kgc()
    try:
        scenario_count = conn.execute("SELECT COUNT(*) c FROM kg_entities WHERE type='e2e_scenario'").fetchone()["c"]
    finally:
        conn.close()
    assert scenario_count == 0  # all 28 collection-owned scenario entities removed

    # module survives
    mod_after = kg.find_entities(EntityType.MODULE, name_contains="Transportation Management")
    assert len(mod_after) == 1
    assert mod_after[0]["id"] == mod_before[0]["id"]


async def test_shared_module_and_test_case_entities_survive_rollback(monkeypatch, tg_dir):
    _seed_tm_kb_file(tg_dir, "88888888-aaaa-bbbb-cccc-000000000007", 4, eligible=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    collection = await _registered_collection()

    kg = KnowledgeGraph()
    coverage_before = kg.get_module_coverage()
    tm_before = next(r for r in coverage_before if r["name"] == "Transportation Management")
    assert tm_before["tc_count"] == 4

    await otm_lib.rollback_scenario_library(
        collection["collection_key"], collection["content_hash"], actor_id=1, confirm=True,
    )

    coverage_after = kg.get_module_coverage()
    tm_after = next(r for r in coverage_after if r["name"] == "Transportation Management")
    assert tm_after["tc_count"] == 4  # the 4 reviewed test cases (shared, not collection-owned) survive intact


async def test_graph_projection_ownership_ledger_scoped_to_one_collection():
    collection_a = await otm_lib.register_scenario_library(actor_id=1, collection_key="otm_global_3pl_operations_a")
    collection_b = await otm_lib.register_scenario_library(actor_id=1, collection_key="otm_global_3pl_operations_b")

    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        owned_a = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_graph_projections WHERE collection_id=?",
            (collection_a["id"],),
        )).fetchone()
        owned_b = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_graph_projections WHERE collection_id=?",
            (collection_b["id"],),
        )).fetchone()
    assert owned_a[0] == 28
    assert owned_b[0] == 28

    await otm_lib.rollback_scenario_library(
        collection_a["collection_key"], collection_a["content_hash"], actor_id=1, confirm=True,
    )

    async with otm_lib._repo.connection(otm_lib.DatabaseDomain.AUTOMATION) as conn:
        remaining_b = await (await conn.execute(
            "SELECT COUNT(*) c FROM otm_scenario_library_graph_projections WHERE collection_id=?",
            (collection_b["id"],),
        )).fetchone()
    assert remaining_b[0] == 28  # collection B's ledger/entities untouched by A's rollback


async def test_no_prohibited_terminology_in_product_surface():
    """Product-facing API/UI-adjacent surfaces must contain none of the
    retired terms. This checks the module's own source text (not the
    historical docs/DECISIONS.md ADR narrative, which records what was
    decided AT THE TIME and is out of scope for this scrub)."""
    import inspect
    source = inspect.getsource(otm_lib)
    lowered = source.lower()
    for term in ("dhl", "\"otm_dhl_pilot", "'otm_dhl_pilot"):
        assert term not in lowered, f"prohibited term {term!r} found in core/otm_scenario_library.py"
    # "pilot"/"demo" as bare words are retired from identifiers; a residual
    # prose mention inside a historical/ADR-style docstring is not checked
    # here — the terminology scan (packet verification step) covers that
    # across the whole repo with the appropriate exclusions.


async def test_no_run_or_automate_route_for_scenario_library():
    from app import app
    paths = {r.path for r in app.routes}
    otm_paths = [p for p in paths if "otm-scenario-library" in p]
    assert otm_paths  # the feature's routes do exist
    assert not any("execute" in p or "/run" in p or "automate" in p.lower() for p in otm_paths)
