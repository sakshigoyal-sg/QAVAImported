"""Governed Oracle Source Catalog — management layer over data/oracle_source_catalog.json,
data/oracle_module_source_catalog.json, and data/oracle_github_discovery.json.

Every source in these files was verified live (HTTP check) before being added — see each
file's _meta.extension_policy. This module enforces the same policy in code: add_source()
never marks a record 'approved' on creation, and verify_url() is the only path that can
promote a source's status based on a live check.
"""
import json
import urllib.request
import urllib.error
from datetime import date
from pathlib import Path
from typing import List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SOURCE_CATALOG_PATH = DATA_DIR / "oracle_source_catalog.json"
MODULE_CATALOG_PATH = DATA_DIR / "oracle_module_source_catalog.json"
GITHUB_DISCOVERY_PATH = DATA_DIR / "oracle_github_discovery.json"
RELEASE_CATALOG_PATH = DATA_DIR / "oracle_release_source_catalog.json"

REQUIRED_FIELDS = [
    "source_id", "name", "category", "root_url", "owner", "authority_level",
    "priority", "authentication", "crawler", "parser", "update_frequency",
    "estimated_pages", "expected_entity_types", "expected_relationships",
    "supported_modules", "supported_features", "versioning", "incremental_updates",
]


def _load(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Source catalog file not found: {path}")
    return json.loads(path.read_text())


def _save(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, default=str))


class SourceCatalog:
    """Query and manage the governed Oracle source catalog."""

    def __init__(self):
        self._catalog = _load(SOURCE_CATALOG_PATH)
        self._modules = _load(MODULE_CATALOG_PATH)
        self._github = _load(GITHUB_DISCOVERY_PATH)
        self._releases = _load(RELEASE_CATALOG_PATH)

    def reload(self) -> None:
        self._catalog = _load(SOURCE_CATALOG_PATH)
        self._modules = _load(MODULE_CATALOG_PATH)
        self._github = _load(GITHUB_DISCOVERY_PATH)
        self._releases = _load(RELEASE_CATALOG_PATH)

    # ---- read ----

    def list_categories(self) -> List[dict]:
        out = []
        for cat_id, cat in self._catalog["categories"].items():
            sources = cat.get("sources", [])
            out.append({
                "category_id": cat_id,
                "name": cat["name"],
                "priority": cat.get("priority"),
                "source_count": len(sources),
                "approved_count": sum(1 for s in sources if s.get("status") == "approved" or s.get("status") == "active"),
            })
        return out

    def list_sources(self, category: Optional[str] = None, status: Optional[str] = None) -> List[dict]:
        out = []
        for cat_id, cat in self._catalog["categories"].items():
            if category and cat_id != category:
                continue
            for src in cat.get("sources", []):
                if status and src.get("status") != status:
                    continue
                out.append(src)
        return out

    def get_source(self, source_id: str) -> Optional[dict]:
        for src in self.list_sources():
            if src["source_id"] == source_id:
                return src
        return None

    def get_module_catalog(self, pillar: str) -> Optional[dict]:
        return self._modules["pillars"].get(pillar)

    def list_module_pillars(self) -> List[str]:
        return list(self._modules["pillars"].keys())

    def get_doc_seeds(self) -> List[tuple]:
        """Governed replacement for oracle_doc_scraper.py's old hardcoded DOC_SEEDS
        list. Returns (pillar_name, module_code, url) tuples — one per doc_roots
        entry per pillar (a pillar like CX with two doc roots yields two tuples).
        Only pillars with status='approved' are included; 'not_onboarded' pillars
        (e.g. EPM) are excluded until promoted."""
        out = []
        for pillar, info in self._modules["pillars"].items():
            if info.get("status") != "approved":
                continue
            for url in info.get("doc_roots", []):
                out.append((pillar, pillar, url))
        return out

    def github_repos(self, should_ingest_only: bool = False) -> List[dict]:
        repos = self._github["repositories"]
        if should_ingest_only:
            repos = [r for r in repos if r.get("should_ingest")]
        return repos

    def get_release_sources(self, release: str) -> List[tuple]:
        """Governed replacement for release_ingester.py's old hardcoded
        _RELEASE_SOURCES dict. Returns (label, module, url) tuples — same shape
        the ingester already consumes — sourced from
        data/oracle_release_source_catalog.json. status is informational only;
        all entries for a release are returned regardless of approved/deprecated
        (release_ingester's own release-mismatch guard is what actually protects
        against ingesting off-release content from a stale URL pattern)."""
        entries = self._releases["releases"].get(release.strip().upper(), [])
        return [(e["label"], e["module"], e["url"]) for e in entries]

    def list_catalogued_releases(self) -> List[str]:
        return list(self._releases["releases"].keys())

    # ---- write (approval workflow) ----

    def add_source(self, category: str, record: dict) -> dict:
        """Add a new source in 'pending_approval' status. Never auto-approves —
        the extension_policy requires a live verify_url() call before approval."""
        missing = [f for f in REQUIRED_FIELDS if f not in record]
        if missing:
            raise ValueError(f"Source record missing required fields: {missing}")
        if category not in self._catalog["categories"]:
            raise ValueError(f"Unknown category: {category}")

        record = dict(record)
        record["category"] = category
        record["status"] = "pending_approval"
        record["approval_date"] = None
        record["last_reviewed"] = date.today().isoformat()
        record.setdefault("verified", {"http_status": None, "checked_at": None})

        self._catalog["categories"][category].setdefault("sources", []).append(record)
        self._catalog["_meta"]["last_reviewed"] = date.today().isoformat()
        _save(SOURCE_CATALOG_PATH, self._catalog)
        return record

    def approve_source(self, source_id: str) -> bool:
        src = self._find_mutable(source_id)
        if not src:
            return False
        if not src.get("verified", {}).get("http_status"):
            raise ValueError(
                f"Cannot approve {source_id}: no successful live verification on record. Call verify_url() first."
            )
        src["status"] = "approved"
        src["approval_date"] = date.today().isoformat()
        _save(SOURCE_CATALOG_PATH, self._catalog)
        return True

    def deprecate_source(self, source_id: str, reason: str = "") -> bool:
        src = self._find_mutable(source_id)
        if not src:
            return False
        src["status"] = "deprecated"
        src["last_reviewed"] = date.today().isoformat()
        if reason:
            src["deprecation_reason"] = reason
        _save(SOURCE_CATALOG_PATH, self._catalog)
        return True

    def verify_url(self, source_id: str, timeout: int = 10, save: bool = True) -> dict:
        """Live HTTP check against root_url. Updates the 'verified' block in place.
        A source that starts returning 404 is automatically flagged (status set to
        'deprecated') rather than silently left approved with a stale root_url.

        `save=False` skips the disk write — used by verify_all() to batch a full
        sweep into one write instead of one full-catalog rewrite per source
        (code-review finding, 2026-07-09: the weekly verification sweep was
        doing an O(N) full-file serialize+write per source for what should be
        one write after the loop)."""
        src = self._find_mutable(source_id)
        if not src:
            raise ValueError(f"Unknown source_id: {source_id}")

        url = src["root_url"]
        status_code = None
        try:
            from core.url_safety import validate_outbound_url
            validate_outbound_url(url, label="source URL")   # raises UnsafeURLError -> status None
            req = urllib.request.Request(url, headers={"User-Agent": "QAVA-source-check/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status_code = resp.status
        except urllib.error.HTTPError as e:
            status_code = e.code
        except Exception:
            status_code = None

        src["verified"] = {"http_status": status_code, "checked_at": date.today().isoformat()}
        src["last_reviewed"] = date.today().isoformat()

        if status_code == 404 and src["status"] in ("approved", "active"):
            src["status"] = "deprecated"
            src["deprecation_reason"] = "Automatic: verify_url() got HTTP 404 on a previously approved source."

        if save:
            _save(SOURCE_CATALOG_PATH, self._catalog)
        return src["verified"]

    def verify_all(self, source_ids: List[str], timeout: int = 10) -> dict:
        """Batched verify_url() — checks every source_id, mutating in memory,
        and writes the catalog to disk exactly once at the end instead of once
        per source. Returns {"checked": [...], "newly_deprecated": [...]}."""
        checked, newly_deprecated = [], []
        for source_id in source_ids:
            try:
                result = self.verify_url(source_id, timeout=timeout, save=False)
                checked.append(source_id)
                if result.get("http_status") == 404:
                    newly_deprecated.append(source_id)
            except ValueError:
                continue
        _save(SOURCE_CATALOG_PATH, self._catalog)
        return {"checked": checked, "newly_deprecated": newly_deprecated}

    def _find_mutable(self, source_id: str) -> Optional[dict]:
        for cat in self._catalog["categories"].values():
            for src in cat.get("sources", []):
                if src["source_id"] == source_id:
                    return src
        return None
