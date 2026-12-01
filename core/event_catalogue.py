"""Public, read-only access to the event-booth 26D catalogue.

Separate from core/release_explorer.py on purpose: the public/internal field
boundary for the Oracle AI World booth page is enforced by which file exists
on disk (data/event_catalogue/, built by
scripts/export_26d_event_catalogue.py), not by a runtime filter here that
could regress. This module only reads two known files; it has no concept of
a user or session, so the no-login decision for the event page lives purely
in app.py's route wiring.
"""
import gzip
import hashlib
import json
import os
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data", "event_catalogue", "26D")
CATALOGUE_PATH = os.path.join(DATA_DIR, "catalogue.json")
RELEVANCE_PATH = os.path.join(DATA_DIR, "industry_relevance_map.json")


@lru_cache(maxsize=4)
def _load_json(path: str, mtime: float) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _json(path: str) -> Optional[Any]:
    if not os.path.isfile(path):
        return None
    return _load_json(path, os.path.getmtime(path))


def get_catalogue() -> Optional[dict]:
    """The public 26D catalogue payload, or None if it hasn't been built yet."""
    return _json(CATALOGUE_PATH)


def get_industry_relevance() -> Optional[dict]:
    """The InfoBeans-authored industry relevance map, or None if missing."""
    return _json(RELEVANCE_PATH)


# ── HTTP delivery ────────────────────────────────────────────────────────────
# The catalogue is ~850 KB of JSON that every booth visitor's phone downloads on
# conference Wi-Fi. The app has no response compression, so these two public
# files are served pre-compressed (once per file change) with a validator and a
# short cache lifetime: a reload or a second visitor on the same device costs a
# 304, and a first visit costs roughly a seventh of the bytes.
_PATHS = {"catalogue": CATALOGUE_PATH, "relevance": RELEVANCE_PATH}
_CACHE_CONTROL = "public, max-age=300"


@lru_cache(maxsize=8)
def _variants(path: str, mtime: float) -> Tuple[bytes, bytes, str]:
    with open(path, "rb") as f:
        raw = f.read()
    json.loads(raw)  # fail loudly on a truncated or hand-broken file instead of serving it
    etag = 'W/"%s"' % hashlib.new("sha1", raw).hexdigest()[:20]
    return raw, gzip.compress(raw, 6, mtime=0), etag


def _strip_weak(tag: str) -> str:
    tag = tag.strip()
    return tag[2:] if tag.startswith("W/") else tag


def _etag_matches(if_none_match: str, etag: str) -> bool:
    wanted = _strip_weak(etag)
    for part in (if_none_match or "").split(","):
        if part.strip() == "*" or _strip_weak(part) == wanted:
            return True
    return False


def http_parts(which: str, accept_encoding: str = "", if_none_match: str = "") -> Optional[Tuple[int, bytes, Dict[str, str]]]:
    """(status, body, headers) for one public booth file, or None if it has not been built.

    `which` is "catalogue" or "relevance". The body is the file's own JSON bytes,
    gzip-compressed when the client accepts it; a matching If-None-Match gets a
    bodiless 304."""
    path = _PATHS.get(which)
    if not path or not os.path.isfile(path):
        return None
    raw, gz, etag = _variants(path, os.path.getmtime(path))
    headers = {"ETag": etag, "Cache-Control": _CACHE_CONTROL, "Vary": "Accept-Encoding"}
    if _etag_matches(if_none_match, etag):
        return 304, b"", headers
    if "gzip" in (accept_encoding or "").lower():
        headers["Content-Encoding"] = "gzip"
        return 200, gz, headers
    return 200, raw, headers


# ─── Lead-capture abuse controls (SEC-083) ───────────────────────────────────
# POST /api/event/26d-impact/leads is public (no login). It used to rate-limit
# on request.client.host alone: behind a reverse proxy every visitor shares the
# proxy's address — one abuser (or a busy booth) locked everybody out — and the
# obvious fix of trusting X-Forwarded-For blindly would let any client pick its
# own bucket. Everything here is in-process (no new infrastructure) and bounded.

import ipaddress
import threading
import time as _time
from typing import Iterable, List


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.environ.get(name, "") or default)))
    except ValueError:
        return default


def _parse_networks(raw: str) -> List[Any]:
    nets = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            continue        # a typo in config must not open the door: ignore that entry
    return nets


def trusted_proxy_networks() -> List[Any]:
    """EVENT_TRUSTED_PROXIES: comma-separated IPs / CIDRs of the reverse proxies
    in front of this server. Empty (the default) = trust no forwarding header,
    i.e. exactly the previous behaviour."""
    return _parse_networks(os.environ.get("EVENT_TRUSTED_PROXIES", ""))


def _in_networks(ip: str, nets: Iterable[Any]) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in n for n in nets)


def client_ip(peer: Optional[str], forwarded_for: Optional[str], nets: Optional[List[Any]] = None) -> str:
    """The address to rate-limit on. X-Forwarded-For is honoured ONLY when the
    direct peer is a configured trusted proxy; then the header is walked from
    the right (entries appended by our own proxies) and the first address that
    is not itself a trusted proxy is the client. Anything malformed falls back
    to the peer. A spoofed header from an untrusted peer is ignored."""
    nets = trusted_proxy_networks() if nets is None else nets
    peer = (peer or "unknown").strip() or "unknown"
    if not nets or not forwarded_for or not _in_networks(peer, nets):
        return peer
    hops = [h.strip() for h in forwarded_for.split(",") if h.strip()]
    for hop in reversed(hops[-20:]):
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return peer       # malformed chain: don't guess
        if not _in_networks(hop, nets):
            return hop
    return peer


_DEVICE_ID_RE = None


def clean_device_id(raw: Optional[str]) -> str:
    """Optional opaque per-browser id the booth page may send (X-Event-Device).
    Client-chosen, so it only ever *narrows* a bucket; it never lifts the
    per-IP or global ceilings."""
    import re as _re
    global _DEVICE_ID_RE
    if _DEVICE_ID_RE is None:
        _DEVICE_ID_RE = _re.compile(r"^[A-Za-z0-9_-]{8,64}$")
    raw = (raw or "").strip()
    return raw if _DEVICE_ID_RE.match(raw) else ""


class LeadRateLimiter:
    """Sliding-window limits for the public lead form, layered so one abuser
    cannot block the booth:

      * per device (when the page sends X-Event-Device): EVENT_LEAD_PER_DEVICE_PER_MIN (5)
      * per client IP: EVENT_LEAD_PER_IP_PER_MIN (5) without a device id — the
        previous behaviour — or EVENT_LEAD_SHARED_IP_PER_MIN (30) with one, so a
        venue Wi-Fi NAT shared by many visitors is not locked out by one of them
      * per work email: EVENT_LEAD_PER_EMAIL_PER_10MIN (3) stored submissions
      * global ceiling: EVENT_LEAD_GLOBAL_PER_MIN (120) — protects storage
        against a distributed flood

    `store` is any dict (app.py passes its module-level table so tests can
    reset it). Thread-safe; memory bounded by pruning idle keys."""

    _MAX_KEYS = 5000
    _lock = threading.Lock()      # class-wide: app.py builds a limiter per request over one shared store

    def __init__(self, store: Optional[dict] = None) -> None:
        self._store = store if store is not None else {}

    @staticmethod
    def limits() -> Dict[str, int]:
        return {
            "device": _env_int("EVENT_LEAD_PER_DEVICE_PER_MIN", 5, 1, 1000),
            "ip": _env_int("EVENT_LEAD_PER_IP_PER_MIN", 5, 1, 1000),
            "shared_ip": _env_int("EVENT_LEAD_SHARED_IP_PER_MIN", 30, 1, 5000),
            "email": _env_int("EVENT_LEAD_PER_EMAIL_PER_10MIN", 3, 1, 100),
            "global": _env_int("EVENT_LEAD_GLOBAL_PER_MIN", 120, 1, 100000),
        }

    def _recent(self, key: str, now: float, window: float) -> list:
        kept = [t for t in self._store.get(key, []) if t > now - window]
        self._store[key] = kept
        return kept

    def _prune(self, now: float) -> None:
        if len(self._store) <= self._MAX_KEYS:
            return
        for k in [k for k, v in self._store.items() if not v or v[-1] <= now - 600]:
            self._store.pop(k, None)

    def check_request(self, ip: str, device: str = "", now: Optional[float] = None) -> Optional[str]:
        """Count one submission attempt. Returns None when allowed, else the
        user-facing 429 message (nothing is counted for a refused attempt)."""
        now = _time.time() if now is None else now
        lim = self.limits()
        with self._lock:
            self._prune(now)
            g = self._recent("global", now, 60)
            if len(g) >= lim["global"]:
                return "The booth is receiving a lot of submissions right now — please try again in a minute"
            ip_key = f"ip:{ip}"
            ip_hits = self._recent(ip_key, now, 60)
            dev_key = f"dev:{device}" if device else ""
            dev_hits = self._recent(dev_key, now, 60) if dev_key else []
            ip_cap = lim["shared_ip"] if device else lim["ip"]
            if len(ip_hits) >= ip_cap or (dev_key and len(dev_hits) >= lim["device"]):
                return "Too many submissions from this device — please wait a moment and try again"
            g.append(now)
            ip_hits.append(now)
            if dev_key:
                dev_hits.append(now)
        return None

    def check_email(self, email: str, now: Optional[float] = None) -> Optional[str]:
        """Count one stored submission for this email (call just before the write)."""
        now = _time.time() if now is None else now
        key = "email:" + hashlib.sha256((email or "").strip().lower().encode()).hexdigest()[:24]
        with self._lock:
            hits = self._recent(key, now, 600)
            if len(hits) >= self.limits()["email"]:
                return "This email address has already been submitted several times — please try again later"
            hits.append(now)
        return None
