"""
Adversarial security tests for /api/webhooks/execution — Wave 0 / Packet 0.1 v2
(ADR-047, supersedes ADR-038's design after a second review found the
single-global-secret design let any caller with the secret claim any
project_id via the request body).

Runs against an isolated temporary SQLite DB (monkeypatch core.database.DB_PATH)
— never data/portal.db. core.knowledge_graph.graph._conn() re-imports DB_PATH
from core.database on every call, so it picks up the same patched path
transparently; app.py's `_db` alias is the same core.database module object,
so it does too.

Run with: python -m pytest tests/test_webhook_security.py -v
"""
import hashlib
import hmac
import json
import time
import uuid

import httpx
import pytest

import core.database as _database
from app import app
from core.database import (
    create_project, create_user, create_webhook_source, init_db,
    rotate_webhook_source_secret,
)
from core.knowledge_graph import EntityType, KnowledgeGraph
from core.settings import settings

_SECRET = "test-webhook-secret-not-real"


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _sign(body: bytes, secret: str, timestamp: str) -> str:
    signed_material = f"{timestamp}.".encode() + body
    return hmac.new(secret.encode(), signed_material, hashlib.sha256).hexdigest()


def _headers(source_id: str, secret: str, body: bytes, timestamp: str = None) -> dict:
    ts = timestamp or str(time.time())
    return {
        "X-Webhook-Source-Id": source_id,
        "X-Webhook-Signature": _sign(body, secret, ts),
        "X-Webhook-Timestamp": ts,
    }


def _payload(**overrides) -> bytes:
    base = {
        "delivery_id": f"delivery-{uuid.uuid4().hex[:12]}",
        "test_case_id": "TC-WEBHOOK-001",
        "status": "pass",
        "run_id": "run-001",
    }
    base.update(overrides)
    return json.dumps(base).encode()


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    """Isolated DB for every test in this file — never the real data/portal.db."""
    db_path = tmp_path / "test_webhook_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setattr(settings, "execution_webhook_rate_limit_per_minute", 1000)
    monkeypatch.setattr(settings, "execution_webhook_stale_processing_seconds", 300)
    yield db_path


@pytest.fixture()
async def project_a(_temp_db):
    """A user + a project + a webhook source authorized for that project."""
    await init_db()
    user = await create_user(f"webhooktest-{uuid.uuid4().hex[:8]}@example.com", "webhooktest", "not-a-real-hash")
    proj = await create_project(user["id"], "Project A", "Acme", ["ERP"])
    await create_webhook_source("source-a", proj["id"], "custom", _SECRET, user["id"])
    return {"user_id": user["id"], "project_id": proj["id"], "source_id": "source-a"}


@pytest.fixture()
async def project_b(project_a):
    """A second, unrelated project + its own webhook source — for cross-project tests."""
    proj = await create_project(project_a["user_id"], "Project B", "Widgets Inc", ["SCM"])
    await create_webhook_source("source-b", proj["id"], "custom", _SECRET, project_a["user_id"])
    return {"project_id": proj["id"], "source_id": "source-b"}


def _seed_test_case(project_id: int, tc_id: str, kb_entry_id: str = "") -> str:
    kg = KnowledgeGraph()
    props = {"tc_id": tc_id}
    if kb_entry_id:
        props["kb_entry_id"] = kb_entry_id
    return kg.add_entity(EntityType.TEST_CASE, f"Test case {tc_id}", props=props, project_id=str(project_id))


# ── Authentication ──────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_missing_headers_rejected(project_a):
    body = _payload()
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body)
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_unknown_source_id_rejected(project_a):
    body = _payload()
    headers = _headers("no-such-source", _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_wrong_secret_rejected(project_a):
    body = _payload()
    headers = _headers(project_a["source_id"], "wrong-secret", body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_tampered_body_rejected(project_a):
    body = _payload()
    ts = str(time.time())
    tampered = body.replace(b'"pass"', b'"fail"')
    headers = {
        "X-Webhook-Source-Id": project_a["source_id"],
        "X-Webhook-Signature": _sign(body, _SECRET, ts),  # signed over the ORIGINAL body
        "X-Webhook-Timestamp": ts,
    }
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=tampered, headers=headers)
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_expired_timestamp_rejected(project_a):
    body = _payload()
    ts = str(time.time() - 3600)
    headers = _headers(project_a["source_id"], _SECRET, body, ts)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 401


@pytest.mark.anyio
async def test_nan_timestamp_rejected(project_a):
    body = _payload()
    headers = _headers(project_a["source_id"], _SECRET, body, "nan")
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 401


# ── Tenant binding (the review's primary finding) ───────────────────────────

@pytest.mark.anyio
async def test_valid_signature_nonexistent_project_source_creation_fails(project_a):
    """A webhook source can never be scoped to a nonexistent project —
    create_webhook_source explicitly checks (the schema's own FK is declared
    but not actually enforced at runtime; see that function's docstring).
    This is what makes 'valid signature, nonexistent project' actually
    impossible by construction, rather than a runtime check the route has to
    remember to perform."""
    with pytest.raises(ValueError):
        await create_webhook_source("source-ghost", 999999, "custom", _SECRET, project_a["user_id"])


@pytest.mark.anyio
async def test_authenticated_source_cannot_claim_another_project(project_a, project_b):
    """Body claims project_b's ID, but the request is signed with source_a's
    secret (authorized only for project_a) — must be rejected, not silently
    redirected or silently accepted using the body's value."""
    _seed_test_case(project_b["project_id"], "TC-IN-B")
    body = _payload(test_case_id="TC-IN-B", project_id=project_b["project_id"])
    headers = _headers(project_a["source_id"], _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 403


@pytest.mark.anyio
async def test_test_case_from_another_project_rejected(project_a, project_b):
    """source_a is correctly authenticated for project_a, but the tc_id it
    references only exists in project_b — must not cross the boundary."""
    _seed_test_case(project_b["project_id"], "TC-ONLY-IN-B")
    body = _payload(test_case_id="TC-ONLY-IN-B")
    headers = _headers(project_a["source_id"], _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 404


@pytest.mark.anyio
async def test_kb_entry_from_another_project_not_touched(project_a, project_b, tmp_path):
    """A KB entry explicitly tagged with project_b's ID must never have its
    confidence changed by a webhook authenticated for project_a, even if the
    tc_id/kb_entry_id pairing otherwise lines up."""
    import pathlib
    kb_dir = pathlib.Path(__file__).parent.parent / "knowledge_base" / "test_generation"
    kb_dir.mkdir(parents=True, exist_ok=True)
    kb_id = f"kb-webhook-test-{uuid.uuid4().hex[:8]}"
    kb_file = kb_dir / f"{kb_id}.json"
    kb_file.write_text(json.dumps({"kb_id": kb_id, "confidence": 0.5, "project_id": project_b["project_id"]}))
    try:
        _seed_test_case(project_a["project_id"], "TC-WITH-KB", kb_entry_id=kb_id)
        body = _payload(test_case_id="TC-WITH-KB", kb_entry_id=kb_id)
        headers = _headers(project_a["source_id"], _SECRET, body)
        async with _client() as client:
            resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
        assert resp.status_code == 200
        # The test case update itself succeeds (it's project_a's own test case);
        # only the cross-project KB confidence write must be skipped.
        after = json.loads(kb_file.read_text())
        assert after["confidence"] == 0.5, "KB entry belonging to a different project must not be touched"
    finally:
        kb_file.unlink(missing_ok=True)


# ── Idempotency + lifecycle ──────────────────────────────────────────────────

@pytest.mark.anyio
async def test_same_delivery_id_fresh_timestamp_not_reapplied(project_a):
    """The exact bug the review flagged: a provider retry with a FRESH
    timestamp (very common in real webhook retry behavior) must still be
    recognized as the same event via delivery_id, not treated as new."""
    _seed_test_case(project_a["project_id"], "TC-RETRY")
    delivery_id = f"delivery-{uuid.uuid4().hex[:12]}"

    body1 = _payload(delivery_id=delivery_id, test_case_id="TC-RETRY")
    headers1 = _headers(project_a["source_id"], _SECRET, body1)
    async with _client() as client:
        first = await client.post("/api/webhooks/execution", content=body1, headers=headers1)
    assert first.status_code == 200
    assert first.json().get("duplicate") is not True

    # Same delivery_id, different timestamp/signature (a real retry).
    body2 = _payload(delivery_id=delivery_id, test_case_id="TC-RETRY")
    headers2 = _headers(project_a["source_id"], _SECRET, body2, str(time.time() + 5))
    async with _client() as client:
        second = await client.post("/api/webhooks/execution", content=body2, headers=headers2)
    assert second.status_code == 200
    assert second.json()["duplicate"] is True

    kg = KnowledgeGraph()
    matched = kg.find_entity_by_prop(EntityType.TEST_CASE, str(project_a["project_id"]), "tc_id", "TC-RETRY")
    assert matched["props"]["execution_count"] == 1, "retry with a fresh timestamp must not double-apply the mutation"


@pytest.mark.anyio
async def test_processing_failure_then_retry_succeeds(project_a, monkeypatch):
    """Simulates a crash after the event is claimed but before processing
    completes (FAILED state) — a retry with the SAME delivery_id must
    actually reprocess, not be silently treated as a successful duplicate."""
    _seed_test_case(project_a["project_id"], "TC-CRASH")
    delivery_id = f"delivery-{uuid.uuid4().hex[:12]}"
    body = _payload(delivery_id=delivery_id, test_case_id="TC-CRASH")
    headers = _headers(project_a["source_id"], _SECRET, body)

    import core.knowledge_graph.graph as _graph_module
    original_add_entity = _graph_module.KnowledgeGraph.add_entity
    def _boom(self, *a, **kw):
        raise RuntimeError("simulated processing crash")
    monkeypatch.setattr(_graph_module.KnowledgeGraph, "add_entity", _boom)

    async with _client() as client:
        first = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert first.status_code == 500

    monkeypatch.setattr(_graph_module.KnowledgeGraph, "add_entity", original_add_entity)

    body2 = _payload(delivery_id=delivery_id, test_case_id="TC-CRASH")
    headers2 = _headers(project_a["source_id"], _SECRET, body2, str(time.time() + 5))
    async with _client() as client:
        second = await client.post("/api/webhooks/execution", content=body2, headers=headers2)
    assert second.status_code == 200
    assert second.json().get("duplicate") is not True, "a FAILED event must be genuinely retried, not skipped as a duplicate"

    kg = KnowledgeGraph()
    matched = kg.find_entity_by_prop(EntityType.TEST_CASE, str(project_a["project_id"]), "tc_id", "TC-CRASH")
    assert matched["props"]["execution_count"] == 1


@pytest.mark.anyio
async def test_retry_after_kb_step_failure_does_not_double_count_kg(project_a, monkeypatch):
    """ADR-047 follow-up regression: a failure in the KB confidence-update
    step, which runs AFTER the KG counter mutation has already landed, must
    not cause a retry to re-apply that KG increment a second time. This is
    distinct from test_processing_failure_then_retry_succeeds above, which
    forces the failure IN the KG step itself (nothing has landed yet, so a
    full redo on retry is correct there). Here the KG write already
    succeeded before the crash — claim_webhook_event's kg_applied flag
    (set via mark_webhook_event_kg_applied right after the KG write) is what
    tells the retried attempt to skip straight to the KB step instead of
    redoing the increment."""
    kb_entry_id = f"kb-{uuid.uuid4().hex[:8]}"
    _seed_test_case(project_a["project_id"], "TC-KB-FAIL", kb_entry_id=kb_entry_id)
    delivery_id = f"delivery-{uuid.uuid4().hex[:12]}"
    body = _payload(delivery_id=delivery_id, test_case_id="TC-KB-FAIL", kb_entry_id=kb_entry_id)
    headers = _headers(project_a["source_id"], _SECRET, body)

    import app as _app_module
    original_kb_update = _app_module._update_kb_confidence_for_webhook
    def _boom(*a, **kw):
        raise RuntimeError("simulated KB confidence-update crash")
    monkeypatch.setattr(_app_module, "_update_kb_confidence_for_webhook", _boom)

    async with _client() as client:
        first = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert first.status_code == 500

    kg = KnowledgeGraph()
    matched = kg.find_entity_by_prop(EntityType.TEST_CASE, str(project_a["project_id"]), "tc_id", "TC-KB-FAIL")
    assert matched["props"]["execution_count"] == 1, "KG mutation must have landed even though the later KB step failed"
    assert matched["props"]["pass_count"] == 1

    monkeypatch.setattr(_app_module, "_update_kb_confidence_for_webhook", original_kb_update)

    body2 = _payload(delivery_id=delivery_id, test_case_id="TC-KB-FAIL", kb_entry_id=kb_entry_id)
    headers2 = _headers(project_a["source_id"], _SECRET, body2, str(time.time() + 5))
    async with _client() as client:
        second = await client.post("/api/webhooks/execution", content=body2, headers=headers2)
    assert second.status_code == 200
    assert second.json().get("duplicate") is not True, "a FAILED event must be genuinely retried, not skipped as a duplicate"

    matched2 = kg.find_entity_by_prop(EntityType.TEST_CASE, str(project_a["project_id"]), "tc_id", "TC-KB-FAIL")
    assert matched2["props"]["execution_count"] == 1, "retry after a KB-step-only failure must NOT re-apply the already-landed KG increment"
    assert matched2["props"]["pass_count"] == 1


@pytest.mark.anyio
async def test_retry_after_processed_mark_failure_does_not_double_blend_kb(project_a, monkeypatch):
    """ADR-048 regression, the mirror-image gap: _update_kb_confidence_for_webhook's
    blend (`0.7*old_confidence + 0.3*pass_rate`) is NOT idempotent — old_confidence
    is read fresh from the KB file every call, so re-running an
    already-succeeded blend would blend the already-blended value a second
    time. This test forces the crash in the narrowest possible window: AFTER
    the KB step itself has already succeeded, in the final
    mark_webhook_event_processed call — a real scenario distinct from
    test_retry_after_kb_step_failure_does_not_double_count_kg above (which
    forces the failure INSIDE the KB step, before it succeeds). kb_applied is
    what makes a retry skip the KB step entirely here, not just recompute it
    with the same inputs."""
    kb_entry_id = f"kb-{uuid.uuid4().hex[:8]}"
    _seed_test_case(project_a["project_id"], "TC-KB-ONCE", kb_entry_id=kb_entry_id)
    delivery_id = f"delivery-{uuid.uuid4().hex[:12]}"
    body = _payload(delivery_id=delivery_id, test_case_id="TC-KB-ONCE", kb_entry_id=kb_entry_id)
    headers = _headers(project_a["source_id"], _SECRET, body)

    import app as _app_module
    calls = []
    def _count(entry_id, proj_id, pass_rate):
        calls.append((entry_id, proj_id, pass_rate))
    monkeypatch.setattr(_app_module, "_update_kb_confidence_for_webhook", _count)

    call_count = {"n": 0}
    original_mark_processed = _database.mark_webhook_event_processed
    async def _boom_once(*a, **kw):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("simulated crash right after the KB step, before marking processed")
        return await original_mark_processed(*a, **kw)
    monkeypatch.setattr(_database, "mark_webhook_event_processed", _boom_once)

    async with _client() as client:
        first = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert first.status_code == 500
    assert len(calls) == 1, "KB blend should have run exactly once on the first attempt"

    body2 = _payload(delivery_id=delivery_id, test_case_id="TC-KB-ONCE", kb_entry_id=kb_entry_id)
    headers2 = _headers(project_a["source_id"], _SECRET, body2, str(time.time() + 5))
    async with _client() as client:
        second = await client.post("/api/webhooks/execution", content=body2, headers=headers2)
    assert second.status_code == 200
    assert second.json().get("duplicate") is not True, "a FAILED event must be genuinely retried, not skipped as a duplicate"

    assert len(calls) == 1, "retry after a processed-mark-only failure must NOT re-invoke the (non-idempotent) KB blend a second time"

    kg = KnowledgeGraph()
    matched = kg.find_entity_by_prop(EntityType.TEST_CASE, str(project_a["project_id"]), "tc_id", "TC-KB-ONCE")
    assert matched["props"]["execution_count"] == 1, "KG must also not be double-applied in this scenario"


@pytest.mark.anyio
async def test_concurrent_duplicate_deliveries_apply_once(project_a):
    """Two literally-simultaneous deliveries of the same event. Real SQLite
    lock contention between the KG's sync connection and the events table's
    async connection means BOTH concurrent attempts can legitimately get a
    transient failure (409 in-flight, or 500 from add_entity() raising
    KGWriteError when lock contention outlasts its retries — see
    core/knowledge_graph/graph.py — which turns a would-be-silently-lost KG
    write into a detectable, retryable failure instead of a false PROCESSED).
    That's acceptable: real webhook systems resolve races via retry, not by
    guaranteeing the first parallel attempt wins. What must never happen: a
    double-applied mutation, or the event stuck unrecoverable — a sequential
    retry after the race must succeed exactly once."""
    import asyncio

    _seed_test_case(project_a["project_id"], "TC-CONCURRENT")
    delivery_id = f"delivery-{uuid.uuid4().hex[:12]}"
    body = _payload(delivery_id=delivery_id, test_case_id="TC-CONCURRENT")
    headers = _headers(project_a["source_id"], _SECRET, body)

    async with _client() as client:
        results = await asyncio.gather(
            client.post("/api/webhooks/execution", content=body, headers=headers),
            client.post("/api/webhooks/execution", content=body, headers=headers),
        )
        statuses = [r.status_code for r in results]
        for s in statuses:
            assert s in (200, 409, 500), f"unexpected status in {statuses}"

        if 200 not in statuses:
            # Both attempts lost the race — retry sequentially, same delivery_id,
            # exactly what a real sender's at-least-once retry would do.
            retry = await client.post(
                "/api/webhooks/execution", content=body,
                headers=_headers(project_a["source_id"], _SECRET, body, str(time.time() + 1)),
            )
            assert retry.status_code == 200, f"a sequential retry after a lost race must succeed, got {statuses} then {retry.status_code}"

    kg = KnowledgeGraph()
    matched = kg.find_entity_by_prop(EntityType.TEST_CASE, str(project_a["project_id"]), "tc_id", "TC-CONCURRENT")
    assert matched["props"]["execution_count"] == 1, "concurrent identical deliveries must apply the mutation exactly once, never zero or twice"


# ── Schema validation ────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_json_array_body_rejected_with_400_not_500(project_a):
    body = json.dumps([1, 2, 3]).encode()
    headers = _headers(project_a["source_id"], _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 400


@pytest.mark.anyio
async def test_unknown_provider_rejected(project_a):
    body = _payload(provider="not-a-real-provider")
    headers = _headers(project_a["source_id"], _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 400


@pytest.mark.anyio
async def test_missing_delivery_id_rejected(project_a):
    body = json.dumps({"test_case_id": "TC-X", "status": "pass"}).encode()
    headers = _headers(project_a["source_id"], _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 400


@pytest.mark.anyio
async def test_provider_omitted_accepted_for_non_custom_source(project_a):
    """Regression guard: `provider` must default to None, not "custom" — a
    default of "custom" would make the mismatch check always fire for any
    source provisioned with a real, non-custom provider (e.g. --provider
    jira) whose sender correctly omits the documented-optional field,
    silently rejecting every one of its deliveries with 403."""
    jira_source_id = "source-jira"
    await create_webhook_source(jira_source_id, project_a["project_id"], "jira", _SECRET, project_a["user_id"])
    _seed_test_case(project_a["project_id"], "TC-NO-PROVIDER")

    body = json.dumps({
        "delivery_id": f"delivery-{uuid.uuid4().hex[:12]}",
        "test_case_id": "TC-NO-PROVIDER",
        "status": "pass",
        "run_id": "run-no-provider",
    }).encode()  # deliberately omits "provider"
    headers = _headers(jira_source_id, _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["provider"] == "jira"


@pytest.mark.anyio
async def test_oversized_request_rejected(project_a, monkeypatch):
    monkeypatch.setattr(settings, "execution_webhook_max_body_bytes", 100)
    body = _payload(metadata={"padding": "x" * 500})
    headers = _headers(project_a["source_id"], _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 413


# ── The >500-entity scan-cap bug ─────────────────────────────────────────────

@pytest.mark.anyio
async def test_exact_match_beyond_500_entities(project_a):
    """The original find_entities(limit=500) scan would miss a real test
    case if 500+ others existed first. find_entity_by_prop() must not have
    this cap."""
    kg = KnowledgeGraph()
    for i in range(510):
        kg.add_entity(EntityType.TEST_CASE, f"Filler {i}", props={"tc_id": f"TC-FILLER-{i}"},
                      project_id=str(project_a["project_id"]))
    _seed_test_case(project_a["project_id"], "TC-BEYOND-CAP")

    body = _payload(test_case_id="TC-BEYOND-CAP")
    headers = _headers(project_a["source_id"], _SECRET, body)
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["tc_matched"] is True


# ── Secret rotation ──────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_secret_rotation_grace_window(project_a):
    """Old secret keeps working during the grace window; new secret works
    immediately; after rotation with a zero grace window, the old secret is
    rejected."""
    new_secret = "rotated-secret-not-real"
    ok = await rotate_webhook_source_secret(project_a["source_id"], new_secret, grace_period_seconds=300)
    assert ok

    _seed_test_case(project_a["project_id"], "TC-ROTATE-OLD")
    body_old = _payload(test_case_id="TC-ROTATE-OLD")
    headers_old = _headers(project_a["source_id"], _SECRET, body_old)
    async with _client() as client:
        resp_old = await client.post("/api/webhooks/execution", content=body_old, headers=headers_old)
    assert resp_old.status_code == 200, "old secret must still work within the grace window"

    _seed_test_case(project_a["project_id"], "TC-ROTATE-NEW")
    body_new = _payload(test_case_id="TC-ROTATE-NEW")
    headers_new = _headers(project_a["source_id"], new_secret, body_new)
    async with _client() as client:
        resp_new = await client.post("/api/webhooks/execution", content=body_new, headers=headers_new)
    assert resp_new.status_code == 200, "new secret must work immediately after rotation"


@pytest.mark.anyio
async def test_secret_rejected_after_grace_window_expires(project_a):
    await rotate_webhook_source_secret(project_a["source_id"], "rotated-2", grace_period_seconds=-1)
    body = _payload()
    headers = _headers(project_a["source_id"], _SECRET, body)  # the now-expired old secret
    async with _client() as client:
        resp = await client.post("/api/webhooks/execution", content=body, headers=headers)
    assert resp.status_code == 401
