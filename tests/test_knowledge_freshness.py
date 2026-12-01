from datetime import date

from core.knowledge_freshness import freshness, plan_update

T = date(2026, 12, 1)
REC = {"knowledge_class": "release_documentation", "release": "26D", "last_verified": "2026-11-20", "evidence_class": "inspected_oracle_artifact"}


def st(rec, target="26D", today=T):
    return freshness(rec, target, today)["status"]


def test_ingestion_date_is_not_verification():
    assert st({**REC, "last_verified": None, "created_at": "2026-12-01", "ingested_at": "2026-12-01"}) == "unverified"


def test_current_stale_and_release_mismatch():
    assert st(REC) == "current"
    assert st({**REC, "last_verified": "2026-06-01"}) == "stale"
    assert st({**REC, "release": "26B"}) == "release_mismatch"            # a 26B edition is not evidence for 26D
    assert st({**REC, "release": "26B", "applies_to": ["26D"]}) == "current"


def test_release_independent_class_ignores_release_but_not_age():
    r = {"knowledge_class": "foundational_functional", "release": "26B", "last_verified": "2026-10-01", "evidence_class": "inspected_oracle_artifact"}
    assert st(r) == "current"
    assert st({**r, "last_verified": "2025-01-01"}) == "stale"


def test_superseded_unknown_class_and_weak_evidence():
    assert st({**REC, "superseded_by": "x"}) == "superseded"
    assert st({**REC, "knowledge_class": "nope"}) == "unknown_class"
    assert st({**REC, "evidence_class": "announcement"}) == "evidence_insufficient"
    assert st({"knowledge_class": "fusion_claw", "last_verified": "2026-11-30", "evidence_class": "announcement"}) == "evidence_insufficient"


def test_every_class_has_policy_fields():
    from core.knowledge_freshness import load_policy
    cl = load_policy()["classes"]
    assert len(cl) == 9
    for c in cl.values():
        assert {"release_bound", "verification_window_days", "min_evidence", "identity", "update"} <= set(c)


def test_incremental_update_behaviour():
    old = {"id": "a", "release": "26B", "content_hash": "h1"}
    base = {"knowledge_class": "release_documentation"}
    assert plan_update(None, {**base, "release": "26B", "content_hash": "h1"})["action"] == "create"
    assert plan_update(old, {**base, "release": "26B", "content_hash": "h1"})["action"] == "reverify_only"
    assert plan_update(old, {**base, "release": "26B", "content_hash": "h2"})["action"] == "update_in_place_archive_previous"
    p = plan_update(old, {**base, "release": "26D", "content_hash": "h2"})
    assert p["action"] == "create_new_release_record" and p["supersede_candidate"] == "a"
    # release-independent class: same source, new content is an in-place update even if the edition label changed
    assert plan_update(old, {"knowledge_class": "foundational_functional", "release": "26D", "content_hash": "h3"})["action"] == "update_in_place_archive_previous"
