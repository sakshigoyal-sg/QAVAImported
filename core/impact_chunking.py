"""
Release-impact scaling helpers: token-budgeted chunking of the release text,
bounded-concurrency/retry dispatch policy, and a deterministic merge of the
per-chunk LLM results (core/impact_analyzer.py is the only caller).

Why this exists (2026-11 review): ``analyze_release_impact`` used to push the
*whole* release text through ``_smart_truncate(.., 32_000)`` and a single (or
two pillar-group) LLM call(s). For the 643-feature Oracle 26D catalogue
(~158K chars / ~39K tokens) that meant (a) ~80% of the catalogue was silently
dropped before the model ever saw it, and (b) on TPM-capped providers (Groq /
Cerebras, ~8K tokens per request) the one call that remained was still too
large — a guaranteed, non-retryable 413 that used to end as a *completed* job
reporting "0 modules impacted" (see analyze_release_impact's failure policy).

Everything here is pure (stdlib only, no I/O, no LLM) so it can be unit-tested
with no mocks. Small inputs take the exact pre-existing code path — this module
only changes behaviour when the release text does not fit one call's budget
(see ``needs_text_chunking``).

Tunables (environment, read at call time so tests can monkeypatch them; none of
them is a feature flag — the defaults reproduce the old behaviour for any input
that used to fit one call):
  IMPACT_MAX_CHUNKS            hard cap on excerpts per analysis (default 40)
  IMPACT_CHUNK_CONCURRENCY     parallel excerpts on non-TPM-capped providers (default 4)
  IMPACT_FAILED_CHUNK_COOLOFF  seconds to wait before the one retry pass over
                               failed excerpts (default 20)
  IMPACT_TIGHT_TPM_CEILING     tokens/request ceiling assumed for Groq/Cerebras
                               (default 8000 — the figure from the 2026-10-05
                               incident; raise it if your tier is larger)
"""
import json
import os
import re
from typing import Callable, Dict, List, Optional

CHARS_PER_TOKEN = 4
# Historical single-call budget of impact_analyzer._smart_truncate — any text up
# to this size is analysed exactly as before.
DEFAULT_CHUNK_CHARS = 32_000
DEFAULT_OUTPUT_TOKENS = 6_000
TIGHT_OUTPUT_TOKENS = 3_000
MIN_CHUNK_CHARS = 2_000
TPM_SAFETY_MARGIN = 0.8
# Mirrors core/test_generator.py::_TIGHT_TPM_PROVIDERS (kept local so this module
# stays dependency-free).
TIGHT_TPM_PROVIDERS = frozenset({"groq", "cerebras"})


# ─── Tunables ────────────────────────────────────────────────────────────────

def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(str(os.environ.get(name, "")).strip() or default)
    except ValueError:
        value = default
    return max(lo, min(hi, value))


def max_chunks() -> int:
    return _env_int("IMPACT_MAX_CHUNKS", 40, 1, 200)


def chunk_concurrency() -> int:
    return _env_int("IMPACT_CHUNK_CONCURRENCY", 4, 1, 16)


def failed_chunk_cooloff_seconds() -> int:
    return _env_int("IMPACT_FAILED_CHUNK_COOLOFF", 20, 0, 300)


def tight_tpm_ceiling() -> int:
    return _env_int("IMPACT_TIGHT_TPM_CEILING", 8000, 2000, 200_000)


# ─── Budgets ─────────────────────────────────────────────────────────────────

def estimate_tokens(chars: int) -> int:
    """Approximate token count for ``chars`` characters (chars / 4, rounded up)."""
    return (max(0, int(chars)) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN


def is_tight_tpm_provider(provider: Optional[str]) -> bool:
    return (provider or "").strip().lower() in TIGHT_TPM_PROVIDERS


def pass_output_tokens(provider: Optional[str], chunked: bool) -> int:
    """max_tokens for one analysis call. Unchanged (6000) everywhere except an
    excerpt pass on a TPM-capped provider, where the *requested* output counts
    against the per-request ceiling and 6000 would leave no room for input."""
    return TIGHT_OUTPUT_TOKENS if (chunked and is_tight_tpm_provider(provider)) else DEFAULT_OUTPUT_TOKENS


def text_char_budget(provider: Optional[str], overhead_chars: int, output_tokens: int) -> int:
    """Characters of release text one excerpt call may carry. ``overhead_chars`` is
    everything in the request that is not release text (system prompt, schema,
    instructions)."""
    if not is_tight_tpm_provider(provider):
        return DEFAULT_CHUNK_CHARS
    usable = int(tight_tpm_ceiling() * TPM_SAFETY_MARGIN) - int(output_tokens) - estimate_tokens(overhead_chars)
    return max(MIN_CHUNK_CHARS, usable * CHARS_PER_TOKEN)


def needs_text_chunking(provider: Optional[str], text_chars: int, fixed_overhead_chars: int) -> bool:
    """True when the release text must be split across several calls.

    1. The text is larger than the historical single-call budget — the old code
       truncated it (silently dropping content) here.
    2. The provider is TPM-capped and the one request would exceed its per-request
       ceiling (a guaranteed 413 that ``_call_with_retry`` correctly refuses to
       retry).
    Everything else (every ordinary provider, text <= 32K chars) keeps the
    pre-existing single-call / pillar-group path unchanged."""
    if text_chars > DEFAULT_CHUNK_CHARS:
        return True
    if is_tight_tpm_provider(provider) and text_chars > 0:
        estimated = estimate_tokens(fixed_overhead_chars + text_chars) + DEFAULT_OUTPUT_TOKENS
        return estimated > int(tight_tpm_ceiling() * TPM_SAFETY_MARGIN)
    return False


# ─── Text chunking ───────────────────────────────────────────────────────────

_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+\S")
_CONTINUED_SUFFIX = " (continued)"


def _is_heading(line: str) -> bool:
    return bool(_HEADING_RE.match(line or ""))


def _split_oversize_line(line: str, limit: int) -> List[str]:
    """Hard-split a single line longer than ``limit`` at whitespace where possible."""
    pieces: List[str] = []
    while len(line) > limit:
        cut = line.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        pieces.append(line[:cut].rstrip())
        line = line[cut:].lstrip()
    if line:
        pieces.append(line)
    return pieces or [""]


def _last_boundary(lines: List[str], total_len: int) -> int:
    """Index at which to cut ``lines`` so a chunk ends on a blank line / before a
    heading, searching only the last ~half of the chunk (so a boundary never
    produces a tiny chunk). 0 means "no good boundary — cut at the end"."""
    running = total_len
    for i in range(len(lines) - 1, 0, -1):
        running -= len(lines[i]) + 1
        if running < total_len * 0.5:
            break
        if not lines[i].strip():
            return i + 1
        if _is_heading(lines[i]):
            return i
    return 0


def chunk_release_text(text: str, max_chars: int) -> List[str]:
    """Split ``text`` into excerpts of at most ``max_chars`` characters, cutting on
    blank lines / headings where possible and repeating the active markdown
    heading ("## Payables (continued)") at the top of a continuation excerpt so
    the model keeps the module context. Deterministic; never drops content."""
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]
    limit = max(200, max_chars - min(160, max_chars // 10))  # slack for the repeated heading
    lines: List[str] = []
    for raw in text.splitlines():
        lines.extend(_split_oversize_line(raw, limit))

    chunks: List[str] = []
    cur: List[str] = []
    cur_len = 0
    start_heading = ""  # heading in effect at the start of the current chunk

    def _heading_in(ls: List[str], fallback: str) -> str:
        found = fallback
        for ln in ls:
            if _is_heading(ln):
                found = ln.strip()
        return found

    for ln in lines:
        add = len(ln) + 1
        if cur and cur_len + add > limit:
            cut = _last_boundary(cur, cur_len)
            head, tail = (cur[:cut], cur[cut:]) if cut else (cur, [])
            rendered = "\n".join(head).strip("\n")
            if rendered.strip():
                chunks.append(rendered)
            start_heading = _heading_in(head, start_heading)
            cur = list(tail)
            if start_heading and not (cur and _is_heading(cur[0])):
                base = start_heading[:-len(_CONTINUED_SUFFIX)] if start_heading.endswith(_CONTINUED_SUFFIX) else start_heading
                cur.insert(0, base + _CONTINUED_SUFFIX)
            cur_len = sum(len(x) + 1 for x in cur)
        cur.append(ln)
        cur_len += add
    rendered = "\n".join(cur).strip("\n")
    if rendered.strip():
        chunks.append(rendered)
    return chunks


def plan_text_chunks(text: str, max_chars: int, max_chunk_count: int,
                     condense: Optional[Callable[[str, int], str]] = None) -> Dict:
    """Chunk ``text`` and enforce the excerpt cap. When the cap is exceeded the
    overflow is *condensed* into the final excerpt with ``condense`` (the caller
    passes impact_analyzer._smart_truncate, which keeps AI / deprecation / breaking
    paragraphs) instead of being dropped without a trace — and the loss is
    reported in the returned coverage numbers."""
    chunks = chunk_release_text(text, max_chars)
    total = len(text or "")
    condensed = False
    dropped = 0
    if max_chunk_count and len(chunks) > max_chunk_count:
        keep = chunks[: max_chunk_count - 1]
        tail = "\n\n".join(chunks[max_chunk_count - 1:])
        digest = condense(tail, max_chars) if condense else tail[:max_chars]
        dropped = max(0, len(tail) - len(digest))
        chunks = keep + [digest]
        condensed = True
    return {
        "chunks": chunks,
        "total_chars": total,
        "chunk_count": len(chunks),
        "chunk_char_budget": max_chars,
        "condensed_tail": condensed,
        "condensed_chars_dropped": dropped,
    }


# ─── Deterministic merge ─────────────────────────────────────────────────────

LIST_KEYS = ("impacted_modules", "impacted_configurations", "impacted_integrations",
             "regression_test_areas", "recommended_actions")
SINGULAR_KEYS = ("analysis_date", "document_summary", "overall_risk", "executive_summary")

_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1}
_PRIORITY_RANK = {"p1": 3, "immediate": 3, "p2": 2, "short-term": 2, "short term": 2,
                  "p3": 1, "long-term": 1, "long term": 1}
_CHANGE_TYPE_RANK = {"breaking": 5, "removed": 4, "deprecated": 3, "deprecation": 3,
                     "enhanced": 2, "enhancement": 2, "new": 1, "new feature": 1}
_NOISE_TOKENS = {"oracle", "fusion", "cloud"}


def severity_rank(value) -> int:
    return _SEVERITY_RANK.get(str(value or "").strip().lower(), 0)


def priority_rank(value) -> int:
    return _PRIORITY_RANK.get(str(value or "").strip().lower(), 0)


def _norm(value) -> str:
    tokens = [t for t in re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).split() if t not in _NOISE_TOKENS]
    return " ".join(tokens)


def _dedupe_key(kind: str, item: dict) -> str:
    if kind == "impacted_modules":
        return _norm(item.get("module_name"))
    if kind == "impacted_configurations":
        name = _norm(item.get("config_area"))
        return f"{name}|{_norm(item.get('module'))}" if name else ""
    if kind == "impacted_integrations":
        return _norm(item.get("integration_name"))
    if kind == "regression_test_areas":
        return _norm(item.get("area"))
    if kind == "recommended_actions":
        return _norm(item.get("title"))
    return ""


def _preference(kind: str, item: dict) -> tuple:
    """Higher tuple wins when two items collide: severity / priority first, then
    the richer record (more detail lists), so the survivor is deterministic."""
    detail = sum(len(v) for v in item.values() if isinstance(v, list))
    if kind in ("regression_test_areas", "recommended_actions"):
        return (priority_rank(item.get("priority")), detail)
    if kind == "impacted_integrations":
        return (severity_rank(item.get("severity")),
                _CHANGE_TYPE_RANK.get(str(item.get("change_type") or "").strip().lower(), 0), detail)
    return (severity_rank(item.get("severity")), detail)


def _union(a: list, b: list) -> list:
    seen = set()
    out = []
    for x in list(a or []) + list(b or []):
        marker = _norm(x) if isinstance(x, str) else json.dumps(x, sort_keys=True, default=str)
        if marker in seen:
            continue
        seen.add(marker)
        out.append(x)
    return out


def _combine(base: dict, other: dict) -> dict:
    """Fold ``other`` into ``base`` (the preferred record): list fields are unioned,
    boolean flags OR-ed, free-text descriptions appended when they add something
    (bounded), and empty fields filled in. Nothing is invented."""
    merged = dict(base)
    for key, value in other.items():
        current = merged.get(key)
        if key == "source_excerpts":
            merged[key] = sorted(set(list(current or []) + list(value or [])))
        elif isinstance(value, list):
            merged[key] = _union(current if isinstance(current, list) else [], value)
        elif isinstance(value, bool):
            merged[key] = bool(current) or value
        elif key in ("impact_description", "description") and isinstance(value, str) and value.strip():
            if isinstance(current, str) and current.strip():
                if value.strip() not in current:
                    combined = f"{current.rstrip()} {value.strip()}"
                    merged[key] = combined if len(combined) <= 900 else current
            else:
                merged[key] = value
        elif current in (None, "", [], {}):
            merged[key] = value
    return merged


def merge_pass_results(results: List[Optional[dict]], oracle_release: str,
                       dedupe: bool, tag_excerpts: bool) -> dict:
    """Merge the per-pass LLM results (``None`` / ``{}`` entries = failed passes,
    ignored) into one analysis dict, in a way that does not depend on completion
    order.

    dedupe=False  pillar-group passes (disjoint scopes): plain concatenation.
    dedupe=True   text-excerpt passes: items describing the same module / config /
                  integration / test area / action are collapsed to one record
                  that keeps the highest severity (priority), the union of the
                  detail lists and every contributing excerpt number
                  (``source_excerpts``) as provenance.

    Action ids are always renumbered ``RA-001..`` with ``dependencies`` remapped —
    every pass restarts its own numbering, so a plain concatenation used to
    produce duplicate ids that made dependencies ambiguous."""
    merged: Dict = {
        "release_version": oracle_release,
        "analysis_date": "",
        "document_summary": "",
        "overall_risk": "Medium",
        "executive_summary": "",
    }
    for key in LIST_KEYS:
        merged[key] = []

    excerpt_summaries: List[str] = []
    order: Dict[str, List[str]] = {k: [] for k in LIST_KEYS}
    store: Dict[str, Dict[str, dict]] = {k: {} for k in LIST_KEYS}
    # (pass index, original action id) -> dedupe key of the surviving action
    action_alias: Dict[tuple, str] = {}
    action_origin: Dict[str, List[int]] = {}
    unique_counter = 0

    for pass_idx, res in enumerate(results):
        if not isinstance(res, dict) or not res:
            continue
        for key in SINGULAR_KEYS:
            if not merged[key] and res.get(key):
                merged[key] = res[key]
        if res.get("document_summary"):
            excerpt_summaries.append(str(res["document_summary"]))
        for kind in LIST_KEYS:
            for raw in (res.get(kind) or []):
                if not isinstance(raw, dict):
                    continue
                item = dict(raw)
                if tag_excerpts:
                    item["source_excerpts"] = [pass_idx + 1]
                key = _dedupe_key(kind, item) if dedupe else ""
                if not key:
                    unique_counter += 1
                    key = f"__unique{unique_counter}"
                old_id = str(item.get("action_id") or "") if kind == "recommended_actions" else ""
                existing = store[kind].get(key)
                if existing is None:
                    store[kind][key] = item
                    order[kind].append(key)
                    if kind == "recommended_actions":
                        action_origin[key] = [pass_idx]
                        if old_id:
                            action_alias[(pass_idx, old_id)] = key
                else:
                    if _preference(kind, item) > _preference(kind, existing):
                        store[kind][key] = _combine(item, existing)
                    else:
                        store[kind][key] = _combine(existing, item)
                    if kind == "recommended_actions":
                        action_origin[key].append(pass_idx)
                        if old_id:
                            action_alias[(pass_idx, old_id)] = key

    for kind in LIST_KEYS:
        merged[kind] = [store[kind][k] for k in order[kind]]

    # Renumber actions and remap dependencies through the alias table.
    new_ids = {key: f"RA-{n:03d}" for n, key in enumerate(order["recommended_actions"], 1)}
    for key, action in zip(order["recommended_actions"], merged["recommended_actions"]):
        action["action_id"] = new_ids[key]
        remapped: List[str] = []
        for dep in (action.get("dependencies") or []):
            for origin in action_origin.get(key, []):
                target = action_alias.get((origin, str(dep)))
                if target and target != key and new_ids.get(target) not in remapped:
                    remapped.append(new_ids[target])
                    break
        if "dependencies" in action or remapped:
            action["dependencies"] = remapped

    if excerpt_summaries and dedupe:
        merged["excerpt_summaries"] = excerpt_summaries
    return merged
