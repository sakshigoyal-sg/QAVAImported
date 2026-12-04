"""Dataset manifest, integrity checks, authorization-aware loading and the capability registry for Oracle knowledge assets (A1).

Datasets are declared in data/oracle_knowledge/knowledge_manifest.json (paths, rights references, hashes; never restricted content).
A capability is what the product may claim; it is `available` only when every dataset it needs is present, verified, allowed for
this environment and current. Otherwise it reports why. Rights decide where a dataset may load; availability decides what is claimed.

Storage is behind a tiny read-only interface (`KnowledgeStore`). Only the local filesystem implementation exists; consumers depend
on the interface and on `capability_status()`, not on paths.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Protocol

from core import source_authorization

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "data" / "oracle_knowledge" / "knowledge_manifest.json"

AVAILABLE, DEGRADED, UNAVAILABLE = "available", "degraded", "unavailable"
D_AVAILABLE, D_ABSENT, D_CORRUPT, D_BLOCKED, D_STALE = "available", "absent", "corrupt", "blocked_by_policy", "stale"
ENVIRONMENTS = ("dev", "ci", "staging", "production")


class KnowledgeStore(Protocol):
    """Read-only view of where knowledge files live. Paths are repository-relative, '/'-separated."""

    def exists(self, rel: str) -> bool: ...
    def read_bytes(self, rel: str) -> bytes: ...
    def list_files(self, rel_prefix: str) -> List[str]: ...


class LocalFilesystemStore:
    """Local directories searched in order: a dataset is read from the first root that holds it (so a configured external bundle wins
    over the checkout, and shipped datasets still come from the checkout when the bundle does not carry them)."""

    def __init__(self, root: Path, *fallbacks: Path):
        self.roots = [Path(root), *[Path(f) for f in fallbacks]]
        self.root = self.roots[0]

    def _where(self, rel: str) -> Path:
        r = rel.rstrip("/")
        for root in self.roots:
            if (root / r).exists():
                return root
        return self.roots[0]

    def exists(self, rel: str) -> bool:
        return (self._where(rel) / rel.rstrip("/")).exists()

    def read_bytes(self, rel: str) -> bytes:
        return (self._where(rel) / rel).read_bytes()

    def list_files(self, rel_prefix: str) -> List[str]:
        root = self._where(rel_prefix)
        base = root / rel_prefix.rstrip("/")
        if base.is_file():
            return [rel_prefix.rstrip("/")]
        if not base.is_dir():
            return []
        return sorted(p.relative_to(root).as_posix() for p in base.rglob("*") if p.is_file())


@dataclass
class Settings:
    posture: str = "P0"
    environment: str = "dev"


def settings_from_env(manifest: Optional[Dict[str, Any]] = None) -> Settings:
    default = ((manifest or {}).get("_meta") or {}).get("default_posture", "P0")
    posture = os.environ.get("QAVA_KNOWLEDGE_POSTURE", default).upper()
    env = os.environ.get("QAVA_ENVIRONMENT", "dev").lower()
    if posture not in ("P0", "P1", "P2"):
        posture = "P0"  # unknown value must not widen access
    if env not in ENVIRONMENTS:
        env = "production"  # unknown environment gets the strictest audience
    return Settings(posture, env)


def external_root() -> Optional[Path]:
    """Configured external bundle location (QAVA_KNOWLEDGE_DIR), or None. Lets worktrees and environments share one copy of the
    controlled datasets instead of duplicating them; the directory mirrors repository-relative paths."""
    v = os.environ.get("QAVA_KNOWLEDGE_DIR", "").strip()
    return Path(v).expanduser() if v else None


def default_store() -> LocalFilesystemStore:
    ext = external_root()
    return LocalFilesystemStore(ext, ROOT) if ext else LocalFilesystemStore(ROOT)


def resolve_path(rel: str) -> Path:
    """Where consumers should read a dataset path from: the external bundle when it holds it, otherwise the checkout."""
    ext = external_root()
    if ext and (ext / rel.rstrip("/")).exists():
        return ext / rel.rstrip("/")
    return ROOT / rel.rstrip("/")


def load_manifest(path: Optional[Path] = None) -> Dict[str, Any]:
    return json.loads((path or MANIFEST_PATH).read_text(encoding="utf-8"))


def validate_manifest(manifest: Dict[str, Any], auth_registry: Optional[Dict[str, Any]] = None) -> List[str]:
    """Problems that would break the rights or capability guarantees. Empty list = consistent."""
    problems: List[str] = []
    reg = auth_registry or source_authorization.load_registry()
    known = {s["id"] for s in reg.get("sources", [])}
    ds_ids, seen_paths = set(), set()
    for d in manifest.get("datasets", []):
        did = d.get("id")
        if did in ds_ids:
            problems.append(f"duplicate dataset id {did}")
        ds_ids.add(did)
        if d.get("path") in seen_paths:
            problems.append(f"{did}: duplicate path {d.get('path')}")
        seen_paths.add(d.get("path"))
        p = d.get("path", "")
        if not p or p.startswith("/") or ".." in p.split("/") or "\\" in p:
            problems.append(f"{did}: path {p!r} is not a canonical relative path")
        ups = d.get("upstream_sources") or []
        if not ups:
            problems.append(f"{did}: no upstream_sources recorded")
        for u in ups:
            if u not in known:
                problems.append(f"{did}: unknown source id {u!r} (not in source_authorization.json)")
        restricted = _restricted(d, reg)
        for posture, auds in (d.get("audiences") or {}).items():
            bad = [a for a in auds if a not in ENVIRONMENTS]
            if bad:
                problems.append(f"{did}: unknown audience {bad}")
            if restricted and d.get("distribution") != "controlled":
                problems.append(f"{did}: restricted upstream but distribution is {d.get('distribution')!r}, expected 'controlled'")
            if restricted and any(a != "dev" for a in auds) and posture == "P0":
                problems.append(f"{did}: restricted dataset allowed outside dev under P0")
            if any(s == "infobeans_internal_ombp_workbooks" for s in ups) and any(a != "dev" for a in auds):
                problems.append(f"{did}: OMBP-derived dataset must stay dev-only (ADR-100 hold)")
    cap_ids = set()
    for c in manifest.get("capabilities", []):
        cap_ids.add(c.get("id"))
        for r in c.get("requires", []):
            if r not in ds_ids:
                problems.append(f"capability {c.get('id')}: requires unknown dataset {r!r}")
    for d in manifest.get("datasets", []):
        for cap in d.get("provides", []):
            if cap not in cap_ids:
                problems.append(f"{d.get('id')}: provides unknown capability {cap!r}")
    return problems


def _restricted(dataset: Dict[str, Any], reg: Dict[str, Any]) -> bool:
    """Derived data inherits the most restrictive upstream: restricted when any upstream blocks runtime retrieval."""
    return any(not source_authorization.decision(s, "runtime_retrieval", reg)["allowed"] for s in dataset.get("upstream_sources", []))


def bundle_hash(store: KnowledgeStore, dataset: Dict[str, Any]) -> Dict[str, Any]:
    files = store.list_files(dataset["path"])
    lines = [f"{f}:{hashlib.sha256(store.read_bytes(f)).hexdigest()}" for f in files]
    return {"sha256": hashlib.sha256("\n".join(lines).encode()).hexdigest(), "files": len(files)}


def _allowed_here(dataset: Dict[str, Any], settings: Settings, reg: Dict[str, Any]) -> Optional[str]:
    """None when this environment may load the dataset; otherwise the reason."""
    auds = (dataset.get("audiences") or {}).get(settings.posture)
    if auds is None:  # no entry for the posture: fall back to the nearest stricter one declared
        order = ["P0", "P1", "P2"]
        for p in reversed(order[: order.index(settings.posture)]):
            if p in (dataset.get("audiences") or {}):
                auds = dataset["audiences"][p]
                break
    if auds is None or settings.environment not in auds:
        return f"not permitted for audience {settings.environment!r} under posture {settings.posture}"
    return None  # P1/P2 widen access only through an explicit audience list the owner records in the manifest


def dataset_status(dataset: Dict[str, Any], store: Optional[KnowledgeStore] = None, settings: Optional[Settings] = None,
                   manifest: Optional[Dict[str, Any]] = None, verify: bool = False, reg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """State of one dataset in this environment. `verify=True` recomputes the bundle hash (slow for large bundles)."""
    store = store or default_store()
    settings = settings or settings_from_env(manifest)
    reg = reg or source_authorization.load_registry()
    out = {"id": dataset["id"], "state": D_AVAILABLE, "reason": "", "distribution": dataset.get("distribution"), "path": dataset["path"]}
    blocked = _allowed_here(dataset, settings, reg)
    if blocked:
        return {**out, "state": D_BLOCKED, "reason": blocked}
    if not store.exists(dataset["path"]):
        return {**out, "state": D_ABSENT, "reason": "not present in this environment"}
    files = store.list_files(dataset["path"])
    if not files:
        return {**out, "state": D_ABSENT, "reason": "directory is empty"}
    for rf in dataset.get("required_files", []):
        rel = dataset["path"].rstrip("/") + "/" + rf
        if not store.exists(rel):
            return {**out, "state": D_CORRUPT, "reason": f"required file {rf} missing (partial install)"}
    for f in files:
        if f.endswith(".json"):
            try:
                json.loads(store.read_bytes(f).decode("utf-8"))
            except (OSError, ValueError):
                return {**out, "state": D_CORRUPT, "reason": f"{f} is not valid JSON"}
    expected = dataset.get("bundle") or {}
    if expected.get("sha256") and (verify or dataset.get("distribution") != "controlled"):
        got = bundle_hash(store, dataset)
        if got["sha256"] != expected["sha256"]:
            # a controlled dataset that differs from the recorded bundle is stale (rebuilt locally), not silently trusted
            state = D_STALE if dataset.get("distribution") == "controlled" else D_CORRUPT
            return {**out, "state": state, "reason": f"bundle hash differs from manifest ({got['files']} files, manifest {expected.get('files')})"}
    return out


def capability_status(capability_id: Optional[str] = None, store: Optional[KnowledgeStore] = None, settings: Optional[Settings] = None,
                      manifest: Optional[Dict[str, Any]] = None, verify: bool = False) -> Any:
    """Per-capability availability. One capability when an id is given (None if unknown), otherwise the full list."""
    manifest = manifest or load_manifest()
    store = store or default_store()
    settings = settings or settings_from_env(manifest)
    reg = source_authorization.load_registry()
    ds = {d["id"]: dataset_status(d, store, settings, manifest, verify, reg) for d in manifest.get("datasets", [])}
    caps = []
    for c in manifest.get("capabilities", []):
        parts = [ds[r] for r in c["requires"] if r in ds]
        bad = [p for p in parts if p["state"] != D_AVAILABLE]
        if not bad:
            state, reason = AVAILABLE, ""
        elif len(bad) < len(parts):
            state, reason = DEGRADED, "; ".join(f"{p['id']}: {p['state']} ({p['reason']})" for p in bad)
        else:
            state, reason = UNAVAILABLE, "; ".join(f"{p['id']}: {p['state']} ({p['reason']})" for p in bad)
        caps.append({"id": c["id"], "name": c["name"], "state": state, "reason": reason, "datasets": parts})
    if capability_id is not None:
        return next((c for c in caps if c["id"] == capability_id), None)
    return caps


def summary_line(caps: Optional[Iterable[Dict[str, Any]]] = None) -> str:
    caps = list(caps) if caps is not None else capability_status()
    return "knowledge capabilities: " + ", ".join(f"{c['id']}={c['state']}" for c in caps)
