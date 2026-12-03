"""Oracle GitHub Ingester — Tier 2 pipeline (see docs/KNOWLEDGE_SOURCES.md, ADR-021 in
docs/DECISIONS.md). Ingests README content from a FIXED list of pre-vetted, Oracle-owned
sample repos — never a live GitHub search at ingestion time.

Source list: data/oracle_github_discovery.json, filtered to should_ingest=true (12 repos,
scored via core/source_catalog.py's discovery pass). Adding a repo to that ingest list
requires updating the discovery file + re-approving in docs/KNOWLEDGE_SOURCES.md, same as
any other new root source.

Scope is deliberately narrow: README + repo description/topics only, not full source trees —
enough to ground "does Oracle have a reference pattern for X" questions without taking on
license/parsing complexity a full source-tree ingestion would carry. Stored in the SAME
ChromaDB collection release_ingester.py uses (COLLECTION_ORACLE), tagged
authority_level=secondary so retrieval/prompt-building can rank it below Tier 1 docs content.
"""
from __future__ import annotations

import base64
import json
import logging
import time
from pathlib import Path
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

_DISCOVERY_FILE = Path(__file__).parent.parent.parent.parent / "data" / "oracle_github_discovery.json"
_STATE_FILE = Path(__file__).parent.parent.parent.parent / "data" / "github_ingestion_state.json"

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFusionResearch/1.0)",
    "Accept": "application/vnd.github+json",
}
_REQUEST_DELAY = 1.5
_REQUEST_TIMEOUT = 20


def _load_state() -> dict:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text())
        except Exception:
            pass
    return {"ingested_repos": {}}


def _save_state(state: dict) -> None:
    _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(json.dumps(state, indent=2, default=str))


def _approved_repos() -> list[dict]:
    """Load the fixed, pre-vetted ingest list. Never calls the GitHub search API —
    that's the whole point of ADR-021's narrow reopening."""
    from core.source_catalog import SourceCatalog
    from core.source_authorization import decision, eligible_repos
    if not decision("oracle_github_upl", "automated_collection")["allowed"]:
        return []
    # ADR-100: only repos whose licence was verified as UPL-1.0 (data/oracle_knowledge/github_licence_check.json)
    eligible = set(eligible_repos())
    return [r for r in SourceCatalog().github_repos(should_ingest_only=True) if r.get("repository_name") in eligible]


def _fetch_readme(full_name: str, client: httpx.Client) -> Optional[str]:
    url = f"https://api.github.com/repos/{full_name}/readme"
    try:
        r = client.get(url, headers=_HEADERS, timeout=_REQUEST_TIMEOUT)
        if r.status_code != 200:
            return None
        data = r.json()
        content = data.get("content", "")
        if not content:
            return None
        decoded = base64.b64decode(content).decode("utf-8", errors="ignore")
        return decoded
    except Exception as e:
        logger.debug("[GitHubIngester] README fetch failed for %s: %s", full_name, e)
        return None


def ingest_github_repos(force: bool = False) -> dict:
    """Ingest README content for every should_ingest=true repo in the discovery file.
    Skips already-ingested repos unless force=True. Returns stats dict."""
    repos = _approved_repos()
    if not repos:
        return {"success": False, "error": "No approved repos in data/oracle_github_discovery.json"}

    state = _load_state()
    already_done: dict = state.get("ingested_repos", {})

    stats = {
        "repos_attempted": len(repos),
        "repos_ingested": 0,
        "repos_skipped": 0,
        "chunks_created": 0,
        "errors": 0,
    }

    try:
        from core.copilot.embeddings import chunk_text, embed_texts, embeddings_available
        from core.copilot.vector_store import upsert_chunks, COLLECTION_ORACLE
        _vector_available = embeddings_available()
    except Exception as e:
        logger.warning("[GitHubIngester] Vector store unavailable: %s", e)
        _vector_available = False

    if not _vector_available:
        return {"success": False, "error": "Embeddings unavailable — set OPENAI_API_KEY in .env"}

    with httpx.Client(timeout=_REQUEST_TIMEOUT) as client:
        for repo in repos:
            full_name = repo["repository_name"]
            if not force and full_name in already_done:
                stats["repos_skipped"] += 1
                continue

            time.sleep(_REQUEST_DELAY)
            logger.info("[GitHubIngester] Fetching README for %s", full_name)
            readme = _fetch_readme(full_name, client)
            if not readme or len(readme.strip()) < 100:
                logger.warning("[GitHubIngester] No usable README for %s", full_name)
                stats["errors"] += 1
                continue

            modules = ", ".join(repo.get("modules_covered", []))
            full_text = (
                f"{full_name}. {repo.get('description', '')}. "
                f"Modules: {modules}. Oracle-official sample repository.\n\n{readme}"
            )

            try:
                chunks = chunk_text(full_text)
                if not chunks:
                    stats["errors"] += 1
                    continue
                embeddings = embed_texts(chunks)
                docs = []
                for i, (chunk, emb) in enumerate(zip(chunks, embeddings)):
                    docs.append({
                        "id": f"gh_{full_name.replace('/', '_')}_{i}",
                        "embedding": emb,
                        "text": chunk,
                        "metadata": {
                            "url": repo["html_url"],
                            "repo": full_name,
                            "title": full_name,
                            "module": modules or "cross-pillar",
                            "content_type": "github_sample",
                            "source_type": "github_sample",
                            "authority_level": "secondary",
                            "chunk_index": str(i),
                            "ingested_at": str(int(time.time())),
                        },
                    })
                upsert_chunks(COLLECTION_ORACLE, docs)
                stats["chunks_created"] += len(docs)
                stats["repos_ingested"] += 1
                already_done[full_name] = {
                    "ingested_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "chunks": len(docs),
                }
            except Exception as e:
                logger.warning("[GitHubIngester] Ingest failed for %s: %s", full_name, e)
                stats["errors"] += 1

    state["ingested_repos"] = already_done
    _save_state(state)

    logger.info(
        "[GitHubIngester] Complete — %d repos ingested, %d chunks, %d skipped, %d errors",
        stats["repos_ingested"], stats["chunks_created"], stats["repos_skipped"], stats["errors"],
    )
    stats["success"] = True
    return stats


def get_ingestion_state() -> dict:
    return _load_state()
