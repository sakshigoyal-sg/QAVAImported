"""Oracle Fusion quarterly release calendar — Cohort A standard cadence.

Reads the RULE from data/release_calendar.json (quarter->month mapping,
first/third-Friday pattern) and computes dates for a specific release code
(e.g. "26D") at call time. Never stores a typed-in date for a specific year
— see that file's own _meta.provenance for why the rule itself is still
marked unconfirmed against an Oracle policy page.

A project's real pod dates (which can differ from Cohort A) are recorded
separately per-project — see project_release_cycles.date_source in
core/database.py — never by editing this module or its data file.
"""
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CALENDAR_PATH = DATA_DIR / "release_calendar.json"

_RELEASE_RE = re.compile(r"^(\d{2})([A-D])$")
_QUARTER_ORDER = ["A", "B", "C", "D"]


_CALENDAR_CACHE: dict = {}


def _load_calendar() -> dict:
    """The cadence rule file, cached by (mtime, size): active_release() calls
    standard_window() up to a dozen times per request and each used to re-read
    and re-parse the file. A missing / corrupt file still raises (a wrong date is
    worse than an error)."""
    st = CALENDAR_PATH.stat()
    stamp = (str(CALENDAR_PATH), st.st_mtime_ns, st.st_size)
    cached = _CALENDAR_CACHE.get("calendar")
    if cached and cached[0] == stamp:
        return cached[1]
    data = json.loads(CALENDAR_PATH.read_text())
    _CALENDAR_CACHE["calendar"] = (stamp, data)
    return data


def _as_date(value: Optional[date]) -> date:
    """`today` as a plain date. A datetime (a subclass of date) used to raise
    TypeError at the date/datetime comparison below."""
    if value is None:
        return date.today()
    return value.date() if isinstance(value, datetime) else value


def _default_start(today: date) -> str:
    """First release to walk from when the caller names none: Q1 of LAST year.
    The walk used to start at a hardcoded "26A" with a 12-quarter window, i.e.
    it stopped at 28D and active_release() would have raised ValueError for every
    request after the 28D production date (Nov 2028). A year of look-behind keeps
    the window rolling with the clock while still finding the last shipped
    release."""
    return f"{(today.year - 1) % 100:02d}A"


def parse_release(release: str) -> tuple:
    """Returns (year, quarter_letter) for a release code like '26D'.
    Raises ValueError for anything that doesn't match Oracle's YYQ pattern."""
    m = _RELEASE_RE.match(release.strip().upper())
    if not m:
        raise ValueError(f"Not a recognized Oracle quarterly release code: {release!r}")
    yy, letter = m.groups()
    return 2000 + int(yy), letter


def _nth_friday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    seen = 0
    while True:
        if d.weekday() == 4:  # Friday
            seen += 1
            if seen == n:
                return d
        d += timedelta(days=1)


def standard_window(release: str) -> dict:
    """The Cohort A standard test-pod/production dates for one release,
    computed from data/release_calendar.json's rule. date_source is always
    'standard_cohort_a' here — a project-specific override is a separate,
    project-scoped record, not something this function ever returns."""
    calendar = _load_calendar()
    year, letter = parse_release(release)
    month = calendar["_meta"]["quarter_months"][letter]
    test_pod = _nth_friday(year, month, 1)
    production = _nth_friday(year, month, 3)
    return {
        "release": f"{year - 2000:02d}{letter}",
        "test_pod_date": test_pod.isoformat(),
        "production_date": production.isoformat(),
        "cohort": calendar["_meta"]["cohort"],
        "date_source": "standard_cohort_a",
    }


def next_release(release: str) -> str:
    """The next quarterly release code after this one, e.g. '26D' -> '27A'."""
    year, letter = parse_release(release)
    idx = _QUARTER_ORDER.index(letter)
    if idx == len(_QUARTER_ORDER) - 1:
        return f"{(year + 1) - 2000:02d}A"
    return f"{year - 2000:02d}{_QUARTER_ORDER[idx + 1]}"


def active_release(today: Optional[date] = None, start_from: Optional[str] = None,
                    max_lookahead: int = 12) -> dict:
    """The next release whose standard production date is still ahead of
    `today` (defaults to the real current date), walking forward one quarter
    at a time from `start_from`. Fails closed with ValueError rather than
    guessing if nothing turns up within max_lookahead quarters — that means
    start_from or the calendar rule itself is wrong, not that there's no
    active release."""
    today = _as_date(today)
    release = start_from or _default_start(today)
    for _ in range(max_lookahead):
        window = standard_window(release)
        if date.fromisoformat(window["production_date"]) >= today:
            return window
        release = next_release(release)
    raise ValueError(f"No active release found within {max_lookahead} quarters of {start_from}")


def current_verified_release(today: Optional[date] = None, start_from: Optional[str] = None,
                              max_lookahead: int = 12) -> Optional[dict]:
    """The most recent release whose standard production date has already
    passed — i.e. the last one Oracle has actually shipped — as opposed to
    active_release()'s next, still-upcoming one. This is the release a
    project's own verified reports (Release Assurance, Release Cycle) should
    be built against: Oracle's readiness content for an upcoming release can
    be real and already ingested (e.g. a readiness corpus obtained ahead of
    General Availability) without that release having actually gone live —
    treating it as the project's current, verified state would be wrong even
    though the data itself isn't fabricated. Returns None if even
    `start_from` hasn't gone live yet within `today` (no release has shipped
    within the walked window) rather than guessing backward past it."""
    today = _as_date(today)
    last_verified = None
    release = start_from or _default_start(today)
    for _ in range(max_lookahead):
        window = standard_window(release)
        if date.fromisoformat(window["production_date"]) < today:
            last_verified = window
            release = next_release(release)
            continue
        break
    return last_verified


def readiness_ingestion_status(release: str) -> dict:
    """Whether/when this release's Oracle readiness docs were ingested,
    read directly from release_ingester's own persisted state — never
    re-derived or guessed here."""
    from core.copilot.ingestion.release_ingester import _load_state
    state = _load_state()
    info = state.get("ingested_releases", {}).get(release.strip().upper())
    if not info:
        return {"ingested": False, "message": "Readiness document not yet ingested"}
    return {
        "ingested": True,
        "first_ingested_at": info.get("first_ingested_at"),
        "last_ingested_at": info.get("last_ingested_at"),
        "pages_fetched": info.get("pages_fetched"),
    }
