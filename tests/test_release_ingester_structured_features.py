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

from core.copilot.ingestion import release_ingester as ri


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
