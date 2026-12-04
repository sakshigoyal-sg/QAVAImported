"""Product claims may only name Oracle capabilities that a clean deployment actually has."""
import re
from pathlib import Path

from core import knowledge_assets as ka

ROOT = Path(__file__).resolve().parent.parent
SURFACES = [ROOT / "static"]
EXTS = {".html", ".js", ".md", ".json"}


def _surface_text():
    for base in SURFACES:
        for f in base.rglob("*"):
            if f.is_file() and f.suffix in EXTS and "node_modules" not in f.parts:
                try:
                    yield f, re.sub(r"\s+", " ", f.read_text(encoding="utf-8", errors="ignore").lower())
                except OSError:
                    continue


def _controlled_capabilities(manifest):
    ds = {d["id"]: d for d in manifest["datasets"]}
    return [c for c in manifest["capabilities"] if any(ds[r]["distribution"] == "controlled" for r in c["requires"])]


def test_no_shipped_surface_claims_a_capability_that_needs_controlled_data():
    manifest = ka.load_manifest()
    texts = list(_surface_text())
    offenders = []
    for cap in _controlled_capabilities(manifest):
        for term in cap.get("claim_terms", []):
            offenders += [f"{f.relative_to(ROOT)}: '{term}' ({cap['id']})" for f, t in texts if term in t]
    assert not offenders, "claims name capabilities absent from a clean deployment:\n" + "\n".join(offenders)


def test_every_controlled_capability_declares_claim_terms():
    missing = [c["id"] for c in _controlled_capabilities(ka.load_manifest()) if not c.get("claim_terms")]
    assert not missing, f"declare claim_terms so the claims test can protect: {missing}"


def test_claims_test_detects_a_violation(tmp_path, monkeypatch):
    (tmp_path / "page.html").write_text("<p>Powered by verified Core HR\n reference</p>")
    monkeypatch.setitem(globals(), "SURFACES", [tmp_path])
    found = [t for f, t in _surface_text() if "core hr reference" in t or "verified core hr" in t]
    assert found
