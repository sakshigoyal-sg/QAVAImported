"""
Citation trust tiers (VERIFIED/SUPPORTED/INFERRED) + validation_summary —
unit tests for the review-driven fix in core/impact_analyzer.py.

Fully offline: mocks core.copilot.embeddings / core.copilot.vector_store so
no real ChromaDB or embedding model is needed.

Run with: python -m pytest tests/test_impact_citation_tiers.py -v
"""
from unittest.mock import patch

import pytest

# repo root is on sys.path via tests/conftest.py

from core.impact_analyzer import _enforce_source_citations, _ground_citations_from_kb


def _hit(similarity: float, module: str = "General Ledger", release: str = "26B", url: str = "https://docs.oracle.com/doc"):
    return {"distance": 1.0 - similarity, "metadata": {"module": module, "oracle_release": release, "url": url}, "text": "matching chunk text"}


class TestCitationTierGrounding:
    """_ground_citations_from_kb classifies grounded hits into VERIFIED/SUPPORTED."""

    @patch("core.copilot.vector_store.get_collection")
    @patch("core.copilot.vector_store.search")
    @patch("core.copilot.embeddings.embed_single")
    @patch("core.copilot.embeddings.embeddings_available")
    def test_strong_same_module_match_is_verified(self, mock_avail, mock_embed, mock_search, mock_get_coll):
        mock_avail.return_value = True
        mock_embed.return_value = [0.1, 0.2]
        mock_get_coll.return_value.count.return_value = 5
        # Comfortably clears the same-module bar (0.45 + 0.15 = 0.60)
        mock_search.return_value = [_hit(similarity=0.75, module="General Ledger")]

        items = [{"module_name": "General Ledger", "impact_description": "Posting rules changed for period close"}]
        grounded = _ground_citations_from_kb(items, oracle_release="26B")

        assert grounded == 1
        assert items[0]["citation_tier"] == "VERIFIED"
        assert items[0]["source_citation"] == "https://docs.oracle.com/doc"

    @patch("core.copilot.vector_store.get_collection")
    @patch("core.copilot.vector_store.search")
    @patch("core.copilot.embeddings.embed_single")
    @patch("core.copilot.embeddings.embeddings_available")
    def test_video_and_non_oracle_hits_are_never_cited(self, mock_avail, mock_embed, mock_search, mock_get_coll):
        mock_avail.return_value = True
        mock_embed.return_value = [0.1, 0.2]
        mock_get_coll.return_value.count.return_value = 5
        video = _hit(similarity=0.9, url="https://www.youtube.com/watch?v=abc")
        video["metadata"]["source_type"] = "youtube"
        other = _hit(similarity=0.8, url="https://example.com/oracle.com/page")
        mock_search.return_value = [video, other]

        items = [{"module_name": "General Ledger", "impact_description": "Posting rules changed for period close"}]
        assert _ground_citations_from_kb(items, oracle_release="26B") == 0
        assert "citation_tier" not in items[0]

    @patch("core.copilot.vector_store.get_collection")
    @patch("core.copilot.vector_store.search")
    @patch("core.copilot.embeddings.embed_single")
    @patch("core.copilot.embeddings.embeddings_available")
    def test_weak_same_module_match_is_supported(self, mock_avail, mock_embed, mock_search, mock_get_coll):
        mock_avail.return_value = True
        mock_embed.return_value = [0.1, 0.2]
        mock_get_coll.return_value.count.return_value = 5
        # Clears the same-module bar (0.45) but not the VERIFIED margin (0.60)
        mock_search.return_value = [_hit(similarity=0.50, module="General Ledger")]

        items = [{"module_name": "General Ledger", "impact_description": "Posting rules changed for period close"}]
        grounded = _ground_citations_from_kb(items, oracle_release="26B")

        assert grounded == 1
        assert items[0]["citation_tier"] == "SUPPORTED"

    @patch("core.copilot.vector_store.get_collection")
    @patch("core.copilot.vector_store.search")
    @patch("core.copilot.embeddings.embed_single")
    @patch("core.copilot.embeddings.embeddings_available")
    def test_cross_module_match_is_supported_never_verified(self, mock_avail, mock_embed, mock_search, mock_get_coll):
        mock_avail.return_value = True
        mock_embed.return_value = [0.1, 0.2]
        mock_get_coll.return_value.count.return_value = 5
        # Clears the cross-module bar (0.68) with a very high similarity — still
        # SUPPORTED, not VERIFIED, because the module doesn't match.
        mock_search.return_value = [_hit(similarity=0.95, module="Payroll")]

        items = [{"module_name": "General Ledger", "impact_description": "Posting rules changed for period close"}]
        grounded = _ground_citations_from_kb(items, oracle_release="26B")

        assert grounded == 1
        assert items[0]["citation_tier"] == "SUPPORTED"

    @patch("core.copilot.vector_store.get_collection")
    @patch("core.copilot.vector_store.search")
    @patch("core.copilot.embeddings.embed_single")
    @patch("core.copilot.embeddings.embeddings_available")
    def test_no_match_leaves_tier_unset_until_enforcement(self, mock_avail, mock_embed, mock_search, mock_get_coll):
        mock_avail.return_value = True
        mock_embed.return_value = [0.1, 0.2]
        mock_get_coll.return_value.count.return_value = 5
        mock_search.return_value = []  # no hits at all

        items = [{"module_name": "General Ledger", "impact_description": "Posting rules changed for period close"}]
        grounded = _ground_citations_from_kb(items, oracle_release="26B")

        assert grounded == 0
        assert "citation_tier" not in items[0]


class TestCitationEnforcementFallback:
    """_enforce_source_citations guarantees every item ends up INFERRED unless grounding already tiered it."""

    def test_missing_citation_becomes_inferred(self):
        items = [{"module_name": "General Ledger"}]
        _enforce_source_citations(items, fallback_release="26B")
        assert items[0]["citation_tier"] == "INFERRED"
        assert "Inferred" in items[0]["source_citation"]

    def test_llm_guessed_citation_without_tier_becomes_inferred(self):
        # Simulates an item that got an LLM-guessed source_citation upstream
        # but was never subsequently grounded — must not stay tier-less.
        items = [{"module_name": "General Ledger", "source_citation": "https://oracle.example/guessed"}]
        _enforce_source_citations(items, fallback_release="26B")
        assert items[0]["citation_tier"] == "INFERRED"
        assert items[0]["source_citation"] == "https://oracle.example/guessed"  # not overwritten

    def test_already_tiered_grounded_item_is_untouched(self):
        items = [{"module_name": "General Ledger", "source_citation": "https://oracle.example/real",
                  "citation_tier": "VERIFIED"}]
        _enforce_source_citations(items, fallback_release="26B")
        assert items[0]["citation_tier"] == "VERIFIED"


class TestValidationSummary:
    """core/impact_analyzer.py always attaches a consistent validation_summary
    when ENABLE_AI_VALIDATION=true, regardless of pass/fail."""

    def test_invalid_result_produces_valid_false_summary(self, monkeypatch):
        monkeypatch.setenv("ENABLE_AI_VALIDATION", "true")
        from validation.validator import validate_impact_output

        # Empty impacted_modules → validator's own _score_impact_output returns 0.0
        result = {"impacted_modules": [], "risk_score": 0, "executive_summary": ""}
        vr = validate_impact_output(result)

        assert vr.valid is False
        assert vr.confidence == 0.0

    def test_valid_result_produces_valid_true_summary(self, monkeypatch):
        monkeypatch.setenv("ENABLE_AI_VALIDATION", "true")
        monkeypatch.setenv("AI_VALIDATION_CONFIDENCE", "0.5")
        from validation.validator import validate_impact_output

        result = {
            "impacted_modules": [{"module_name": "GL", "severity": "High"}],
            "risk_score": 40,
            "executive_summary": "Real summary text",
        }
        vr = validate_impact_output(result)

        assert vr.valid is True
