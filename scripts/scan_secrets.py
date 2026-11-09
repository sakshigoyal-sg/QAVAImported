#!/usr/bin/env python3
"""
Repeatable secret scanner for the working tree and the full git history.

Prints FINGERPRINTS ONLY, never a secret value: the first 4 characters, the
length and a sha256 prefix (``sk-a…(108) sha256:1a2b3c4d``). Safe to paste
into a ticket or a CI log.

    .venv/bin/python3 scripts/scan_secrets.py                 # working tree (tracked + untracked-not-ignored)
    .venv/bin/python3 scripts/scan_secrets.py --history       # every blob reachable from any ref
    .venv/bin/python3 scripts/scan_secrets.py --include-ignored logs outputs uploads data
    .venv/bin/python3 scripts/scan_secrets.py --history --compare-env .env --json

``--compare-env PATH`` marks a finding LIVE when its value equals a value in
that dotenv file (compared in memory, never printed), so a hit in history can
be told apart from an already-rotated value. ``--compare-file PATH`` does the
same for a raw key file such as data/.fernet_key.

History mode scans each unique blob once (``git rev-list --all --objects`` +
``git cat-file --batch``) and, for a hit, lists the commits that added or
removed that blob (``git log --all --find-object``).

Exit status: 1 when a HIGH-confidence finding is present in the working tree
(history findings never fail the run: history cannot be fixed without a
rewrite, see docs/security/secrets-and-key-management.md), else 0.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent

# (rule id, confidence, compiled regex, capture group holding the secret)
RULES: List[Tuple[str, str, "re.Pattern[str]", int]] = [
    ("anthropic-api-key", "HIGH", re.compile(r"\b(sk-ant-[A-Za-z0-9_\-]{20,})"), 1),
    ("openrouter-api-key", "HIGH", re.compile(r"\b(sk-or-v1-[A-Za-z0-9]{32,})"), 1),
    ("openai-api-key", "HIGH", re.compile(r"\b(sk-(?:proj-)?(?!ant-)(?!or-v1-)[A-Za-z0-9_\-]{32,})"), 1),
    ("groq-api-key", "HIGH", re.compile(r"\b(gsk_[A-Za-z0-9]{40,})"), 1),
    ("cerebras-api-key", "HIGH", re.compile(r"\b(csk-[A-Za-z0-9]{32,})"), 1),
    ("google-api-key", "HIGH", re.compile(r"\b(AIza[0-9A-Za-z_\-]{35})"), 1),
    ("aws-access-key-id", "HIGH", re.compile(r"\b((?:AKIA|ASIA)[0-9A-Z]{16})\b"), 1),
    ("slack-token", "HIGH", re.compile(r"\b(xox[abprs]-[A-Za-z0-9\-]{10,})"), 1),
    ("slack-webhook", "HIGH", re.compile(r"(https://hooks\.slack\.com/services/[A-Za-z0-9/]{20,})"), 1),
    ("github-token", "HIGH", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})"), 1),
    # Header plus a real base64 body (a bare header in a placeholder/hint is ignored);
    # matched against the whole file in scan_text, not per line.
    ("private-key-block", "HIGH",
     re.compile(r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----)(?:\\n|\s)+[A-Za-z0-9+/=]{40,}"), 1),
    # A Fernet key is 32 random bytes, urlsafe-base64 = 43 chars + "=". Checked
    # further in _is_fernet_key (must decode to exactly 32 bytes). A sha256
    # digest in base64url has the same shape, so this stays MEDIUM unless the
    # whole file is just the key (a key file), which is upgraded to HIGH.
    ("fernet-shaped-key", "MEDIUM", re.compile(r"(?<![A-Za-z0-9_\-])([A-Za-z0-9_\-]{43}=)(?![A-Za-z0-9_\-=])"), 1),
    ("jwt-secret-assignment", "HIGH",
     re.compile(r"\b(?:PORTAL_JWT_SECRET|JWT_SECRET(?:_KEY)?|SECRET_KEY)\s*[=:]\s*[\"']?([^\s\"'#]{12,})"), 1),
    ("fernet-env-assignment", "HIGH", re.compile(r"\bPORTAL_FERNET_KEY\s*[=:]\s*[\"']?([^\s\"'#]{20,})"), 1),
    ("password-in-url", "MEDIUM", re.compile(r"\b[a-z][a-z0-9+.\-]{1,15}://[^\s/:@\"']{1,64}:([^\s@/\"']{3,128})@[^\s\"']"), 1),
    ("password-assignment", "MEDIUM",
     re.compile(r"\b[A-Z0-9_]*(?:PASSWORD|PASSWD)\s*=\s*[\"']?([^\s\"'#]{6,})"), 1),
    ("password-literal", "MEDIUM",
     re.compile(r"[\"'][a-z_]*password[\"']\s*:\s*[\"']([^\"'\s]{6,})[\"']"), 1),
]

# Known-fake values used by tests as credential-shaped bait (redaction tests).
# Keyed by sha256(value)[:16] so the value itself never appears here. A hit
# with one of these fingerprints is reported as allowlisted and never fails
# the run. Add an entry only after confirming the value is synthetic.
ALLOWLIST: Dict[str, str] = {
    "f7c71f069c141588": "tests/test_impact_evidence_classification.py — synthetic sk-ant bait",
    "b31ccb10481bd65a": "tests/test_impact_release_review_fixes.py — synthetic sk-ant bait",
    "63c90ab800e5dbc1": "tests/test_pre_push_hardening.py — synthetic sk-ant bait (abc/xyz/0123 sequence)",
    "6e58828784771ce3": "tests/test_jira_slack_review_fixes.py — synthetic Slack webhook URL",
}

_PLACEHOLDER = re.compile(
    r"(?i)(x{4,}|\.\.\.|your[_\-]|example|placeholder|changeme|change[_\-]me|dummy|redacted|replace|<|>|\$\{|"
    r"\*{3,}|fake|sample|not[_\-]?a[_\-]?real|test[_\-]?key|^password$|^secret$|"
    r"^(?:env|os|self|settings|cfg|config)\.|\()"
)

# Binary/large/generated paths not worth scanning.
_SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".xlsx", ".docx",
                  ".pptx", ".mp4", ".webm", ".woff", ".woff2", ".ttf", ".db", ".sqlite", ".pyc", ".bin", ".onnx",
                  ".pt", ".parquet"}
_SKIP_DIRS = (".git/", ".venv/", "node_modules/", ".fscr-venv/", "vendor/fscr/", "chroma_db/", "__pycache__/")
_MAX_BYTES = 8 * 1024 * 1024


def fingerprint(value: str) -> str:
    # Four leading characters of a long key are its public prefix (sk-a, gsk_);
    # for a short value such as a password they are a real share of the secret,
    # so short values show the length and hash only.
    prefix = value[:4] if len(value) >= 20 else "****"
    return f"{prefix}…({len(value)}) sha256:{hashlib.sha256(value.encode()).hexdigest()[:8]}"


def _is_fernet_key(value: str) -> bool:
    try:
        return len(base64.urlsafe_b64decode(value.encode())) == 32
    except Exception:
        return False


def _looks_placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER.search(value)) or len(set(value)) <= 3


def scan_text(text: str) -> Iterator[Tuple[str, str, str, int]]:
    """Yield (rule, confidence, value, line_no). Values never leave this process."""
    stripped = text.strip()
    whole_file_key = len(stripped) == 44 and _is_fernet_key(stripped)
    seen = set()
    for rule, conf, rx, grp in RULES:
        if rule == "private-key-block":
            for m in rx.finditer(text):
                yield rule, conf, m.group(0)[:80], text.count("\n", 0, m.start()) + 1
    for line_no, line in enumerate(text.splitlines(), start=1):
        if len(line) > 4000:
            line = line[:4000]
        for rule, conf, rx, grp in RULES:
            if rule == "private-key-block":
                continue
            for m in rx.finditer(line):
                value = m.group(grp)
                if rule == "fernet-shaped-key":
                    if not _is_fernet_key(value):
                        continue
                    if whole_file_key:
                        conf = "HIGH"
                    elif re.search(r"(?i)sha|hash|digest|integrity|etag|checksum", line):
                        continue
                if _looks_placeholder(value):
                    continue
                key = (rule, value)
                if key in seen:
                    continue
                seen.add(key)
                yield rule, conf, value, line_no


def load_compare_values(env_files: List[str], raw_files: List[str]) -> Dict[str, str]:
    """value -> label (e.g. '.env:GROQ_API_KEY'). Kept in memory only."""
    known: Dict[str, str] = {}
    for p in env_files:
        path = Path(p)
        if not path.exists():
            continue
        for line in path.read_text(errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip("'\"")
            if len(v) >= 8:
                known[v] = f"{path.name}:{k.strip()}"
    for p in raw_files:
        path = Path(p)
        if path.exists():
            v = path.read_bytes().strip().decode(errors="replace")
            if v:
                known[v] = path.name
    return known


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def _skip(path: str) -> bool:
    return path.startswith(_SKIP_DIRS) or any(f"/{d}" in f"/{path}" for d in _SKIP_DIRS) \
        or Path(path).suffix.lower() in _SKIP_SUFFIXES


def iter_tree_files(include_ignored: List[str]) -> Iterator[str]:
    files = set(_git("ls-files", "-z").split("\0"))
    files |= set(_git("ls-files", "-z", "-o", "--exclude-standard").split("\0"))
    for d in include_ignored:
        base = ROOT / d
        if base.is_file():
            files.add(d)
        elif base.is_dir():
            for f in base.rglob("*"):
                if f.is_file():
                    files.add(str(f.relative_to(ROOT)))
    for f in sorted(x for x in files if x):
        if not _skip(f):
            yield f


def scan_tree(include_ignored: List[str]) -> List[dict]:
    out = []
    for rel in iter_tree_files(include_ignored):
        p = ROOT / rel
        try:
            if not p.is_file() or p.stat().st_size > _MAX_BYTES:
                continue
            text = p.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        for rule, conf, value, line_no in scan_text(text):
            out.append({"where": "tree", "path": rel, "line": line_no, "rule": rule,
                        "confidence": conf, "_value": value})
    return out


def iter_history_blobs() -> Iterator[Tuple[str, str]]:
    """(blob sha, one path it was seen at) for every blob reachable from any ref."""
    objs = _git("rev-list", "--all", "--objects").splitlines()
    candidates = {}
    for line in objs:
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[1] and not _skip(parts[1]):
            candidates.setdefault(parts[0], parts[1])
    if not candidates:
        return
    check = subprocess.run(["git", "cat-file", "--batch-check"], cwd=ROOT, input="\n".join(candidates) + "\n",
                           capture_output=True, text=True, check=True).stdout.splitlines()
    for line in check:
        bits = line.split()
        if len(bits) == 3 and bits[1] == "blob" and int(bits[2]) <= _MAX_BYTES:
            yield bits[0], candidates[bits[0]]


def scan_history() -> List[dict]:
    blobs = list(iter_history_blobs())
    out: List[dict] = []
    proc = subprocess.Popen(["git", "cat-file", "--batch"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert proc.stdin and proc.stdout
    for sha, path in blobs:
        proc.stdin.write(f"{sha}\n".encode())
        proc.stdin.flush()
        header = proc.stdout.readline().split()
        size = int(header[2])
        data = proc.stdout.read(size)
        proc.stdout.read(1)
        text = data.decode("utf-8", errors="replace")
        for rule, conf, value, line_no in scan_text(text):
            out.append({"where": "history", "blob": sha, "path": path, "line": line_no, "rule": rule,
                        "confidence": conf, "_value": value})
    proc.stdin.close()
    proc.wait()
    commit_cache: Dict[str, List[str]] = {}
    for f in out:
        if f["blob"] not in commit_cache:
            commit_cache[f["blob"]] = _git("log", "--all", "--format=%h %cs", f"--find-object={f['blob']}").split("\n")
        f["commits"] = [c for c in commit_cache[f["blob"]] if c]
    return out


def finalize(findings: List[dict], known: Dict[str, str], head_values: Optional[set]) -> List[dict]:
    for f in findings:
        v = f.pop("_value")
        f["fingerprint"] = fingerprint(v)
        f["allowlisted"] = ALLOWLIST.get(hashlib.sha256(v.encode()).hexdigest()[:16])
        f["live_match"] = known.get(v)
        if head_values is not None:
            f["in_working_tree"] = v in head_values
    return findings


def main(argv: Optional[Iterable[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--history", action="store_true", help="also scan every blob in git history")
    ap.add_argument("--include-ignored", nargs="*", default=[], metavar="PATH",
                    help="extra (possibly git-ignored) files/dirs to scan, e.g. logs outputs uploads")
    ap.add_argument("--compare-env", action="append", default=[], metavar="DOTENV")
    ap.add_argument("--compare-file", action="append", default=[], metavar="RAWFILE")
    ap.add_argument("--min-confidence", choices=["HIGH", "MEDIUM"], default="MEDIUM")
    ap.add_argument("--show-allowlisted", action="store_true", help="also list known synthetic test fixtures")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(list(argv) if argv is not None else None)

    known = load_compare_values(args.compare_env, args.compare_file)
    tree = scan_tree(args.include_ignored)
    tree_values = {f["_value"] for f in tree}
    hist = scan_history() if args.history else []
    findings = finalize(tree, known, None) + finalize(hist, known, tree_values)
    if args.min_confidence == "HIGH":
        findings = [f for f in findings if f["confidence"] == "HIGH"]
    allowlisted = [f for f in findings if f["allowlisted"]]
    if not args.show_allowlisted:
        findings = [f for f in findings if not f["allowlisted"]]

    if args.json:
        print(json.dumps(findings, indent=2))
    else:
        for f in findings:
            loc = f"{f['path']}:{f['line']}"
            extra = ""
            if f["where"] == "history":
                extra = f"  commits={','.join(c.split()[0] for c in f['commits'][:6])}" \
                        f"{'…' if len(f['commits']) > 6 else ''}  in_tree={f['in_working_tree']}"
            live = f"  LIVE={f['live_match']}" if f["live_match"] else ""
            print(f"[{f['confidence']:<6}] {f['where']:<7} {f['rule']:<22} {f['fingerprint']}  {loc}{extra}{live}")
        print(f"\n{len(findings)} finding(s): "
              f"{sum(1 for f in findings if f['where'] == 'tree')} working tree, "
              f"{sum(1 for f in findings if f['where'] == 'history')} history"
              f"{'' if args.show_allowlisted else f' ({len(allowlisted)} allowlisted test fixture hit(s) hidden)'}. "
              "Values are never printed.")
    return 1 if any(f["where"] == "tree" and f["confidence"] == "HIGH" and not f["allowlisted"]
                    for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
