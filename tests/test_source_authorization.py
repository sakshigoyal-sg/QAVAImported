"""ADR-100: source-specific authorization gate. No network, no paid calls."""
import copy
import importlib
import json
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from core import source_authorization as sa  # noqa: E402

RESTRICTED = ["oracle_help_center_docs", "oracle_readiness", "oracle_rest_soap_docs", "oracle_security_refs", "oracle_ombp",
              "oracle_customer_connect", "oracle_my_oracle_support", "youtube_oracle_channels", "oracle_ai_terms"]


def test_registry_has_no_unconfirmed_pass():
    assert sa.validate_registry(sa.load_registry()) == []


@pytest.mark.parametrize("source", RESTRICTED)
@pytest.mark.parametrize("action", ["automated_collection", "embedding_indexing", "commercial_product_use", "training_finetuning"])
def test_restricted_sources_block(source, action):
    assert sa.decision(source, action)["allowed"] is False


def test_unknown_source_and_unreadable_registry_block(tmp_path):
    assert sa.decision("nope", "automated_collection")["allowed"] is False
    bad = tmp_path / "x.json"
    bad.write_text("{")
    assert sa.decision("oracle_readiness", "automated_collection", registry=None)["allowed"] is False
    with pytest.raises(sa.SourceNotAuthorized):
        sa.require("oracle_my_oracle_support", "training_finetuning")


def test_forged_allow_needs_a_recorded_confirmation():
    reg = copy.deepcopy(sa.load_registry())
    row = next(s for s in reg["sources"] if s["id"] == "oracle_help_center_docs")
    row["actions"]["automated_collection"] = "allowed"
    assert any("without rights_confirmation" in p for p in sa.validate_registry(reg))
    assert sa.decision("oracle_help_center_docs", "automated_collection", reg)["allowed"] is False
    row["rights_confirmation"] = {"by": "owner", "date": "2026-12-10", "reference": "written permission ref"}
    assert sa.validate_registry(reg) == []
    assert sa.decision("oracle_help_center_docs", "automated_collection", reg)["allowed"] is True


def test_mos_is_never_a_product_source():
    reg = sa.load_registry()
    row = next(s for s in reg["sources"] if s["id"] == "oracle_my_oracle_support")
    assert all(v == "prohibited" for a, v in row["actions"].items() if a != "discovery_access")


def test_only_upl_oracle_repos_are_eligible():
    reg = sa.load_registry()
    for r in reg["github_repositories"]:
        assert r["eligible"] == (r["spdx"] == "UPL-1.0" and r["repo"].split("/")[0] in ("oracle", "oracle-samples"))
    assert "Jay-reddy-adv/Employee-Absence-Trends-by-Department-and-Business-Unit---OTBI" not in sa.eligible_repos()
    from core.copilot.ingestion import github_ingester
    assert {r["repository_name"] for r in github_ingester._approved_repos()} <= set(sa.eligible_repos())


def test_collection_entry_points_are_gated_and_do_no_network(monkeypatch):
    def no_net(*a, **k):
        raise AssertionError("network used by a blocked source")
    monkeypatch.setattr(socket, "socket", no_net)
    base = "core.copilot.ingestion."
    for mod, fn in [("youtube_ingester", "run_youtube_ingestion"), ("oracle_doc_scraper", "run_oracle_doc_ingestion"),
                    ("oracle_product_docs_ingester", "run_product_docs_ingestion"), ("oracle_product_docs_ingester", "ingest_guide"),
                    ("oracle_readiness_ingester", "ingest_all_readiness"), ("release_ingester", "ingest_release")]:
        f = getattr(importlib.import_module(base + mod), fn)
        assert hasattr(f, "__source_gate__"), fn
    from core.copilot.ingestion import oracle_doc_scraper, oracle_product_docs_ingester, release_ingester, youtube_ingester
    for res in (youtube_ingester.run_youtube_ingestion(), oracle_doc_scraper.run_oracle_doc_ingestion(),
                oracle_product_docs_ingester.run_product_docs_ingestion(), release_ingester.ingest_release("26B")):
        assert res["skipped"] is True and res["reason"] == "source_not_authorized"


def test_generated_files_match_the_builder():
    import build_source_authorization as b
    d = b.build()
    assert json.loads((ROOT / "data/oracle_knowledge/source_authorization.json").read_text()) == json.loads(json.dumps(d))
    assert (ROOT / "docs/engineering/source-authorization-matrix.md").read_text() == b.render(d)


def test_every_oracle_fetching_entry_point_references_the_gate():
    """Static guard: a script or ingester that both uses an HTTP client and names docs.oracle.com, YouTube or the readiness
    site must consult core.source_authorization. Liveness-only and metadata-only callers are listed explicitly."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    http = re.compile(r"\b(httpx|requests|urlopen|aiohttp)\b")
    target = re.compile(r"docs\.oracle\.com|youtube\.com|youtu\.be|oracle\.com/webfolder|readiness\.oracle")
    exempt = {"scripts/build_source_authorization.py",   # GitHub licence metadata only
              "scripts/oracle_source_registry.py",        # GitHub commit metadata for UPL repos
              "scripts/ops_healthcheck.py"}               # QAVA's own /health
    missing = []
    for p in list(root.glob("scripts/*.py")) + list((root / "core/copilot/ingestion").glob("*.py")):
        rel = str(p.relative_to(root))
        text = p.read_text(errors="ignore")
        if rel in exempt or not (http.search(text) and target.search(text)):
            continue
        if "source_authorization" not in text:
            missing.append(rel)
    assert not missing, f"fetches Oracle/YouTube content without consulting the ADR-100 gate: {missing}"
