"""Benchmark set integrity: split, counts, ids, and no leakage into retrieval roots."""
import collections
import json
from pathlib import Path

from _controlled_data import requires_dataset

ROOT = Path(__file__).resolve().parent.parent
_PILOT_FILE = ROOT / "evaluation/oracle_benchmark/pilot.json"
# pilot.json is a controlled dataset (it quotes Oracle documentation); the file is not in the shared repository.
PILOT = json.loads(_PILOT_FILE.read_text()) if _PILOT_FILE.exists() else []
NEEDS_PILOT = requires_dataset("evaluation/oracle_benchmark/pilot.json")
QUOTA = {"core_hr": 5, "financials": 3, "scm_procurement": 3, "epm": 1, "security": 2, "config_implementation": 2, "releases_redwood": 2, "integrations_fdi": 2}
ALLOC = {"core_hr": 15, "financials": 10, "scm_procurement": 10, "epm": 5, "security": 5, "config_implementation": 5, "releases_redwood": 5, "integrations_fdi": 5}


@NEEDS_PILOT
def test_allocation_and_split():
    assert len(PILOT) == 60 and len({i["id"] for i in PILOT}) == 60
    assert collections.Counter(i["domain"] for i in PILOT) == ALLOC
    assert sum(i["split"] == "dev" for i in PILOT) == 20 and sum(i["split"] == "test" for i in PILOT) == 40
    assert collections.Counter(i["domain"] for i in PILOT if i["split"] == "dev") == QUOTA
    assert all(i["sme_review"] == "pending" for i in PILOT)


@NEEDS_PILOT
def test_source_pending_excluded_from_scoring():
    pending = [i for i in PILOT if i.get("status") == "source_pending"]
    assert len(pending) == 6 and all(not i.get("expected_facts") for i in pending)


def test_benchmark_is_outside_every_retrieval_or_ingestion_root():
    p = "evaluation/oracle_benchmark"
    for root in ("knowledge_base", "chroma_db", "data/oracle_knowledge", "outputs/oracle_docs_cache"):
        assert not (ROOT / root / "oracle_benchmark").exists()
    ing = (ROOT / "core/copilot/ingestion").rglob("*.py")
    assert not any(p in f.read_text(errors="ignore") for f in ing)


@NEEDS_PILOT
def test_questions_and_expected_facts_do_not_appear_in_the_knowledge_base():
    """Questions and our fact paraphrases must not be retrievable text (the supporting source quotes legitimately are)."""
    kb = "\n".join(f.read_text(errors="ignore").lower() for f in (ROOT / "knowledge_base").glob("*/*.json"))
    for i in PILOT:
        assert i["question"].lower() not in kb
        for f in i.get("expected_facts", []):
            assert f["fact"].lower() not in kb
