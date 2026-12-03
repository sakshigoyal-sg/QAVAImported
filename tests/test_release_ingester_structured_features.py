"""Regression coverage for the 2026-09-29 release-ingestion fix.

Live-verified gap: data/release_features/26C.json claimed 51 total features,
but Oracle's own Financials 26C TOC page alone lists 46, and our entire "Finance"
module (3 combined sources) only had 11. Payroll 26C alone has exactly 10 real
features, which was the ENTIRE old "HCM" module total across 5 combined sources
— the other 4 HCM source pages contributed zero.

Root cause: core/copilot/ingestion/release_ingester.py ran ONE structured-feature
extraction call per MODULE, over all of that module's fetched pages concatenated
together and then hard-truncated to 6000 chars — so only the first source in any
multi-source module had a real chance of surviving to the LLM call. The fix runs
extraction per FETCHED PAGE, accumulating results as pages are fetched, so every
source contributes independently of how much text other sources produced.

These tests cover the two units of the fix directly (not the full network+LLM
ingest_release() pipeline, which needs a live/mocked Oracle site and provider
credentials — out of scope for a fast unit test):
  1. _save_structural_features() de-dupes rows by feature_id (needed now that
     the same feature can legitimately be seen on two chained pages).
  2. ingest_release()'s per-page accumulation: features from a SECOND source
     sharing a module code are no longer silently dropped by a first source's
     content filling the old truncation window.
"""
import json

import pytest

from core.copilot.ingestion import release_ingester as ri


@pytest.fixture(autouse=True)
def _gate_open(monkeypatch):
    """These tests exercise extraction logic with mocked fetches; the source gate (ADR-100) is tested in test_source_authorization.py."""
    from core import source_authorization as sa
    monkeypatch.setattr(sa, "decision", lambda *a, **k: {"allowed": True, "value": "allowed", "conditions": [], "reason": ""})


def test_save_structural_features_dedupes_by_feature_id(tmp_path, monkeypatch):
    # Point the module at a scratch data/release_features dir so this test
    # never touches real 26C/26D catalogue files.
    fake_root = tmp_path / "app_root" / "core" / "copilot" / "ingestion"
    fake_root.mkdir(parents=True)
    monkeypatch.setattr(ri, "__file__", str(fake_root / "release_ingester.py"))

    class _StubTaxonomy:
        def register(self, module, feature_name, release):
            # Both feature names below resolve to the same canonical id —
            # simulating the same feature summarized on two chained pages.
            return "feat_canonical_1"

    monkeypatch.setattr(
        "core.oracle_intelligence.feature_taxonomy.FeatureTaxonomy",
        _StubTaxonomy,
    )

    module_features = {
        "TestModule": [
            {"feature_name": "Widget Approval Rules", "description": "seen on page 1"},
            {"feature_name": "Widget Approval Rule",  "description": "seen again on page 2"},
        ]
    }
    ri._save_structural_features("ZZDEDUPE", module_features)

    out_path = tmp_path / "app_root" / "data" / "release_features" / "ZZDEDUPE.json"
    payload = json.loads(out_path.read_text())
    rows = payload["modules"]["TestModule"]
    assert len(rows) == 1, "duplicate feature_id rows must collapse to one"
    assert rows[0]["feature_id"] == "feat_canonical_1"


def test_per_page_extraction_keeps_features_from_every_source_in_a_module(monkeypatch):
    """The actual regression: two sources sharing one module_code must both
    contribute features, instead of the first source's content silently
    filling the (now-removed) shared truncation window."""
    from core import source_catalog as sc_mod

    # URLs must contain the lowercase release slug — ingest_release()'s own
    # release-mismatch guard skips any fetched page whose final URL doesn't
    # contain it (it's how the real code detects Oracle redirecting a stale
    # release URL onto the current release).
    fake_sources = [
        ("Source A", "SharedModule", "https://example.test/zzshared/a/index.html"),
        ("Source B", "SharedModule", "https://example.test/zzshared/b/index.html"),
    ]
    monkeypatch.setattr(
        sc_mod.SourceCatalog, "get_release_sources", lambda self, release: fake_sources
    )

    monkeypatch.setattr(ri, "_load_state", lambda: {"ingested_releases": {}, "last_checked": {}})
    saved_state = {}
    monkeypatch.setattr(ri, "_save_state", lambda state: saved_state.update(state))

    pages = {
        "https://example.test/zzshared/a/index.html": {
            "title": "Source A", "breadcrumb": "", "text": "Source A body text " * 20,
        },
        "https://example.test/zzshared/b/index.html": {
            "title": "Source B", "breadcrumb": "", "text": "Source B body text " * 20,
        },
    }

    def fake_fetch(url, client):
        return "<html>stub</html>", url

    def fake_parse(html, url):
        return pages[url]

    def fake_discover(html, base_url):
        return []  # no further crawling — one page per source is enough here

    def fake_extract(text, module, release):
        # Return a feature whose name identifies which source's text this was —
        # proves BOTH sources' pages independently reached extraction.
        if "Source A" in text:
            return [{"feature_name": "Feature From A", "change_type": "new",
                      "description": "", "opt_in_required": False, "is_ai_related": False,
                      "effort": None, "how_to_enable": None, "how_to_use": None, "benefits": None}]
        if "Source B" in text:
            return [{"feature_name": "Feature From B", "change_type": "new",
                      "description": "", "opt_in_required": False, "is_ai_related": False,
                      "effort": None, "how_to_enable": None, "how_to_use": None, "benefits": None}]
        return []

    saved_structural = {}

    def fake_save_structural(release, module_features):
        saved_structural.update(module_features)

    monkeypatch.setattr(ri, "_fetch_with_final_url", fake_fetch)
    monkeypatch.setattr(ri, "_parse_html", fake_parse)
    monkeypatch.setattr(ri, "_discover_content_links", fake_discover)
    monkeypatch.setattr(ri, "_extract_structured_features", fake_extract)
    monkeypatch.setattr(ri, "_save_structural_features", fake_save_structural)
    monkeypatch.setattr(ri, "_save_kb_entries", lambda *a, **k: None)
    monkeypatch.setattr(ri, "_save_discovered_agents", lambda *a, **k: None)
    monkeypatch.setattr(ri, "_REQUEST_DELAY", 0)

    stats = ri.ingest_release("ZZSHARED", force=True)

    assert stats["structured_features_extracted"] == 2
    names = {f["feature_name"] for f in saved_structural["SharedModule"]}
    assert names == {"Feature From A", "Feature From B"}, (
        "both sources sharing one module must contribute features — this is "
        "exactly the bug where Source B's content used to be silently dropped"
    )


# ── 2026-10-05 fix: extraction failure must not be silently counted as "zero
# features" ────────────────────────────────────────────────────────────────
#
# Live finding on a real 26D ingestion: once every fallback LLM provider
# (Groq, OpenRouter, Together, Cerebras) started 429/402-ing mid-run, 111 of
# 180 real Oracle pages — effectively all of Procurement, Manufacturing, and
# most of SCM — silently extracted as "zero features", indistinguishable from
# a page the model genuinely read and found nothing on. These tests pin the
# fix: a total-provider-failure must return the _EXTRACTION_FAILED sentinel,
# never bare [], and callers must be able to retry exactly those pages later.

def test_extract_structured_features_returns_sentinel_when_every_provider_fails(monkeypatch):
    monkeypatch.setattr(ri, "_struct_feature_call_anthropic", lambda prompt: None)
    monkeypatch.setattr(ri, "_struct_feature_call_cascade", lambda prompt: None)

    result = ri._extract_structured_features("Some real Oracle page text.", "Procurement", "26D")

    assert result is ri._EXTRACTION_FAILED, (
        "every provider failing must be distinguishable from a page that genuinely "
        "has zero features — returning [] here is the exact regression found live"
    )


def test_extract_structured_features_returns_empty_list_for_genuine_zero(monkeypatch):
    # The model ran successfully and said "no distinct features on this page" —
    # this IS a real [] result, not a failure, and must stay a plain list.
    monkeypatch.setattr(ri, "_struct_feature_call_anthropic", lambda prompt: "[]")

    result = ri._extract_structured_features("A navigation/index page with no features.", "Procurement", "26D")

    assert result == [], "a genuine empty extraction must stay a plain empty list, not the failure sentinel"
    assert result is not ri._EXTRACTION_FAILED


def test_ingest_release_tracks_extraction_failures_separately_from_structural(tmp_path, monkeypatch):
    """Reruns the per-page harness from the test above this one, but the
    extractor now fails outright for one of two sources. The failed source's
    page must be recorded in extraction_failed_urls / extraction_failed_pages,
    and must NOT silently appear as if the module had zero real features."""
    from core import source_catalog as sc_mod

    # Redirect the failed-pages write to a scratch dir, same pattern as
    # test_save_structural_features_dedupes_by_feature_id above — never touch
    # the repo's real data/release_features/ from a unit test.
    fake_root = tmp_path / "app_root" / "core" / "copilot" / "ingestion"
    fake_root.mkdir(parents=True)
    (tmp_path / "app_root" / "data" / "release_features").mkdir(parents=True)
    monkeypatch.setattr(ri, "__file__", str(fake_root / "release_ingester.py"))

    fake_sources = [
        ("Source A", "Procurement", "https://example.test/zzfail/a/index.html"),
        ("Source B", "Procurement", "https://example.test/zzfail/b/index.html"),
    ]
    monkeypatch.setattr(sc_mod.SourceCatalog, "get_release_sources", lambda self, release: fake_sources)
    monkeypatch.setattr(ri, "_load_state", lambda: {"ingested_releases": {}, "last_checked": {}})
    monkeypatch.setattr(ri, "_save_state", lambda state: None)

    pages = {
        "https://example.test/zzfail/a/index.html": {
            "title": "Source A", "breadcrumb": "", "text": "Source A body text " * 20,
        },
        "https://example.test/zzfail/b/index.html": {
            "title": "Source B", "breadcrumb": "", "text": "Source B body text " * 20,
        },
    }

    def fake_extract(text, module, release):
        if "Source A" in text:
            return ri._EXTRACTION_FAILED  # every provider rate-limited for this page
        return [{"feature_name": "Feature From B", "change_type": "new",
                  "description": "", "opt_in_required": False, "is_ai_related": False,
                  "effort": None, "how_to_enable": None, "how_to_use": None, "benefits": None}]

    saved_structural = {}

    monkeypatch.setattr(ri, "_fetch_with_final_url", lambda url, client: ("<html>stub</html>", url))
    monkeypatch.setattr(ri, "_parse_html", lambda html, url: pages[url])
    monkeypatch.setattr(ri, "_discover_content_links", lambda html, base_url: [])
    monkeypatch.setattr(ri, "_extract_structured_features", fake_extract)
    monkeypatch.setattr(ri, "_save_structural_features", lambda release, module_features: saved_structural.update(module_features))
    monkeypatch.setattr(ri, "_save_kb_entries", lambda *a, **k: None)
    monkeypatch.setattr(ri, "_save_discovered_agents", lambda *a, **k: None)
    monkeypatch.setattr(ri, "_REQUEST_DELAY", 0)

    stats = ri.ingest_release("ZZFAIL", force=True)

    assert stats["extraction_failed_pages"] == 1
    assert len(stats["extraction_failed_urls"]) == 1
    assert stats["extraction_failed_urls"][0]["url"] == "https://example.test/zzfail/a/index.html"
    assert stats["extraction_failed_urls"][0]["module"] == "Procurement"
    # Source B's real feature still made it through independently of A's failure.
    assert {f["feature_name"] for f in saved_structural["Procurement"]} == {"Feature From B"}


def test_cascade_retries_once_after_rate_limit_then_succeeds(monkeypatch):
    """A 429 across every fallback provider must trigger one cooldown-and-retry
    pass rather than giving up instantly — this is what recovers a long crawl
    from a transient rate-limit window instead of failing every remaining page."""
    calls = {"n": 0}

    def fake_get_providers():
        return [("groq", "fake-key", "fake-model")]

    def fake_create_client(prov, key):
        return object()

    def fake_call_ai(client, prov, model, system, prompt, max_tokens=4096):
        calls["n"] += 1
        if calls["n"] == 1:
            raise Exception("Error code: 429 - rate limited")
        return '[{"feature_name": "Recovered Feature"}]'

    import core.enterprise_provider as ep_mod
    import core.test_generator as tg_mod
    monkeypatch.setattr(ep_mod, "get_enterprise_providers", fake_get_providers)
    monkeypatch.setattr(tg_mod, "create_ai_client", fake_create_client)
    monkeypatch.setattr(tg_mod, "call_ai", fake_call_ai)
    monkeypatch.setattr(ri.time, "sleep", lambda secs: None)  # don't actually wait in a unit test

    raw = ri._struct_feature_call_cascade("prompt text")

    assert raw == '[{"feature_name": "Recovered Feature"}]'
    assert calls["n"] == 2, "must retry the cascade exactly once after an all-providers 429"


def test_retry_failed_extractions_merges_into_existing_file_without_recrawl(tmp_path, monkeypatch):
    """retry_failed_extractions() must only touch the pages recorded as failed,
    merge their recovered features into the existing {release}.json, and clear
    the failure-record file once every page is resolved — never re-fetch or
    re-extract a page that already has a real (success or genuine-zero) result."""
    fake_root = tmp_path / "app_root" / "core" / "copilot" / "ingestion"
    fake_root.mkdir(parents=True)
    monkeypatch.setattr(ri, "__file__", str(fake_root / "release_ingester.py"))

    data_dir = tmp_path / "app_root" / "data" / "release_features"
    data_dir.mkdir(parents=True)
    (data_dir / "ZZRETRY.json").write_text(json.dumps({
        "modules": {"Finance": [{"feature_name": "Already Resolved", "feature_id": "feat_1"}]}
    }))
    # The failures file lives one level up from release_features/, not inside
    # it — see the note in ingest_release() on why (list_available_releases()
    # globs release_features/*.json as "real release catalogs").
    failures_path = tmp_path / "app_root" / "data" / "_extraction_failures_ZZRETRY.json"
    failures_path.write_text(json.dumps({
        "release": "ZZRETRY",
        "pages": [{"url": "https://example.test/zzretry/proc.htm", "module": "Procurement"}],
    }))

    monkeypatch.setattr(ri, "_fetch_with_final_url",
                         lambda url, client: ("<html>stub</html>", url))
    monkeypatch.setattr(ri, "_parse_html",
                         lambda html, url: {"title": "Proc", "breadcrumb": "", "text": "Procurement page text"})
    monkeypatch.setattr(ri, "_extract_structured_features",
                         lambda text, module, release: [{"feature_name": "Recovered Procurement Feature",
                                                          "change_type": "new", "description": ""}])

    saved_structural = {}
    monkeypatch.setattr(ri, "_save_structural_features",
                         lambda release, module_features: saved_structural.update(module_features))
    monkeypatch.setattr(ri.time, "sleep", lambda secs: None)

    result = ri.retry_failed_extractions("ZZRETRY")

    assert result["recovered_features"] == 1
    assert result["still_failed"] == 0
    assert "Already Resolved" in {f["feature_name"] for f in saved_structural["Finance"]}, (
        "the pre-existing module's features must be preserved, not overwritten"
    )
    assert "Recovered Procurement Feature" in {f["feature_name"] for f in saved_structural["Procurement"]}
    assert not failures_path.exists(), (
        "the failure-record file must be cleared once every page resolves"
    )


# ── 2026-10-05: structured-register-backed catalog build ───────────────────
#
# The user's own point, confirmed live: the external change_register.json is
# already fully ingested into core/release_knowledge.py's SQLite table and
# covers ALL FIVE Oracle pillars, while the web-crawl path above only ever had
# 9 source URLs spanning 2 of them. build_catalog_from_structured_register()
# builds data/release_features/{release}.json directly from that already-
# ingested table — no network fetch, no LLM call, no re-extraction.

def test_build_catalog_from_structured_register_uses_already_ingested_rows(tmp_path, monkeypatch):
    fake_root = tmp_path / "app_root" / "core" / "copilot" / "ingestion"
    fake_root.mkdir(parents=True)
    monkeypatch.setattr(ri, "__file__", str(fake_root / "release_ingester.py"))

    fake_rows = [
        {
            "change_id": "ZZ-F001", "module": "Payables Agent", "feature_name": "Invoice Match Agent",
            "ai_related": 1, "oracle_enablement_classification": "Opt In plus Setup",
            "oracle_impact_classification": "Larger scale", "pillar": "Enterprise Resource Planning",
            "testing_priority": "high", "oracle_reference": "https://docs.oracle.com/zz1",
            "full_row_json": json.dumps({"our_change_nature": "new_functionality",
                                          "summary": "Agent matches invoices automatically."}),
        },
        {
            "change_id": "ZZ-F002", "module": "Candidate Experience", "feature_name": "Resume Parsing Update",
            "ai_related": 0, "oracle_enablement_classification": "None",
            "oracle_impact_classification": "Small scale", "pillar": "Human Capital Management",
            "testing_priority": "low", "oracle_reference": "https://docs.oracle.com/zz2",
            "full_row_json": json.dumps({"our_change_nature": "functional_enhancement",
                                          "summary": "Minor parsing improvement."}),
        },
    ]
    import core.release_knowledge as rk_mod
    monkeypatch.setattr(rk_mod, "list_release_features_sync", lambda release: fake_rows)

    result = ri.build_catalog_from_structured_register("ZZSTRUCT")

    assert result["success"] is True
    assert result["total_features"] == 2
    assert result["modules"] == 2  # one per distinct register module, not a coarse bucket

    out_path = tmp_path / "app_root" / "data" / "release_features" / "ZZSTRUCT.json"
    payload = json.loads(out_path.read_text())
    erp_feature = payload["modules"]["Payables Agent"][0]
    assert erp_feature["feature_id"] == "ZZ-F001", "feature_id must be the register's own durable change_id"
    assert erp_feature["change_type"] == "new"
    assert erp_feature["opt_in_required"] is True
    assert erp_feature["is_ai_related"] is True
    assert erp_feature["description"] == "Agent matches invoices automatically."
    assert erp_feature["effort"] is None, "no real effort field exists in the register — must stay null, not guessed"

    hcm_feature = payload["modules"]["Candidate Experience"][0]
    assert hcm_feature["change_type"] == "enhanced"
    assert hcm_feature["opt_in_required"] is False


def test_build_catalog_from_structured_register_errors_cleanly_when_not_ingested(monkeypatch):
    import core.release_knowledge as rk_mod
    monkeypatch.setattr(rk_mod, "list_release_features_sync", lambda release: [])

    result = ri.build_catalog_from_structured_register("ZZNOTINGESTED")

    assert result["success"] is False
    assert "ZZNOTINGESTED" in result["error"]


# ── 2026-10-05: local-corpus RAG ingestion ──────────────────────────────────
#
# Confirmed live: the already-downloaded Oracle_26D_Release_Notes/ markdown
# corpus is 93.1% real, register-referenced content (see work/26d_local_corpus_
# audit.md). ingest_local_corpus() embeds ONLY referenced, de-duplicated files
# into COLLECTION_ORACLE using the existing chunk_text/embed_texts/upsert_chunks
# machinery — no network fetch, no LLM call — and extends discovered_agents
# via the existing deterministic regex extractor. These tests use a tiny fake
# corpus/register pair rather than the real 3,075-file corpus.

def test_ingest_local_corpus_embeds_only_register_referenced_files(tmp_path, monkeypatch):
    fake_root = tmp_path / "app_root" / "core" / "copilot" / "ingestion"
    fake_root.mkdir(parents=True)
    monkeypatch.setattr(ri, "__file__", str(fake_root / "release_ingester.py"))
    (tmp_path / "app_root" / "data").mkdir(parents=True)

    corpus_root = tmp_path / "corpus"
    (corpus_root / "HCM").mkdir(parents=True)
    (corpus_root / "HCM" / "Feature Summary.md").write_text("# Feature Summary\nTOC only, no real content.")
    (corpus_root / "HCM" / "Real Feature.md").write_text(
        "# Candidate Experience Update\nThis AI Agent helps candidates. The Resume Parser Agent reviews resumes."
    )
    (corpus_root / "HCM" / "Duplicate Copy.md").write_text(
        (corpus_root / "HCM" / "Real Feature.md").read_text()  # byte-identical duplicate
    )

    fake_rows = [{
        "change_id": "ZZ-F100", "module": "Candidate Experience", "feature_name": "Candidate Experience Update",
        "pillar": "Human Capital Management", "oracle_reference": "https://docs.oracle.com/zzfeat",
        "ai_related": 1,
        "full_row_json": json.dumps({
            "our_change_nature": "new_functionality",
            "summary": "Adds an AI agent for candidates.",
            "source_files": "HCM/Real Feature.md;HCM/Duplicate Copy.md",
        }),
    }]
    import core.release_knowledge as rk_mod
    monkeypatch.setattr(rk_mod, "list_release_features_sync", lambda release: fake_rows)

    upserted = {}

    # Stub the embedding/vector-store calls so this test needs no model download
    # or real ChromaDB — same approach as the web-crawl tests above.
    import core.copilot.embeddings as emb_mod
    import core.copilot.vector_store as vs_mod
    monkeypatch.setattr(emb_mod, "embeddings_available", lambda: True)
    monkeypatch.setattr(emb_mod, "embed_texts", lambda texts: [[0.1, 0.2] for _ in texts])

    class _FakeCollection:
        def get(self, include=None):
            return {"ids": []}
    monkeypatch.setattr(vs_mod, "get_collection", lambda name: _FakeCollection())

    def fake_upsert(collection_name, docs):
        for d in docs:
            upserted[d["id"]] = d
        return len(docs)
    monkeypatch.setattr(vs_mod, "upsert_chunks", fake_upsert)

    saved_agents = {}
    monkeypatch.setattr(ri, "_save_discovered_agents", lambda release, agents: saved_agents.setdefault(release, agents))

    result = ri.ingest_local_corpus("ZZCORPUS", str(corpus_root))

    assert result["success"] is True
    assert result["files_excluded_unreferenced"] == 1, "Feature Summary.md must be excluded (not register-referenced)"
    assert result["files_referenced"] == 2, "both Real Feature.md and its duplicate are register-referenced"
    assert result["files_duplicate_skipped"] == 1, "the byte-identical duplicate must not be embedded again"
    assert result["files_embedded"] == 1
    assert len(upserted) >= 1
    one_doc = next(iter(upserted.values()))
    assert one_doc["metadata"]["oracle_release"] == "ZZCORPUS"
    assert one_doc["metadata"]["source_type"] == "oracle_readiness_local_corpus"
    assert one_doc["metadata"]["feature_ids"] == "ZZ-F100"
    assert one_doc["metadata"]["url"] == "https://docs.oracle.com/zzfeat"

    # The deterministic regex agent-extractor must have found the two agent
    # mentions in the real feature's text, tagged with local-corpus provenance.
    agents = saved_agents["ZZCORPUS"]
    assert len(agents) >= 1
    assert all(a["discovered_from"] == "release_ingester_local_corpus" for a in agents)
    assert all(a.get("source_file") for a in agents), "every discovered agent must carry file-level provenance"


def test_ingest_local_corpus_errors_cleanly_when_register_not_ingested(monkeypatch):
    import core.release_knowledge as rk_mod
    monkeypatch.setattr(rk_mod, "list_release_features_sync", lambda release: [])

    result = ri.ingest_local_corpus("ZZNOREG", "/tmp")

    assert result["success"] is False
    assert "ZZNOREG" in result["error"]
