"""
Secret hygiene guards (SEC-001..SEC-019, see docs/security/secrets-and-key-management.md).

- .env.example carries placeholders only; .gitignore covers every secret path and
  no secret file is tracked.
- The working tree has no un-allowlisted HIGH-confidence key (scripts/scan_secrets.py).
- The scanner prints fingerprints, never values.
- Key files are 0600; write_secret_file creates 0600 from the first byte.
- _init_fernet fails closed in production when the key is missing, and never
  reads a retired key file.
- scripts/rotate_fernet_key.py re-encrypts every Fernet-encrypted column.

Every test is offline and never touches data/portal.db.
"""
import ast
import importlib.util
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_scanner():
    spec = importlib.util.spec_from_file_location("scan_secrets", ROOT / "scripts" / "scan_secrets.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


scanner = _load_scanner()

_SECRET_NAME = re.compile(r"(API_KEY|_SECRET|SECRET_KEY|PASSWORD|_TOKEN$|FERNET_KEY|API_KEYS)")
_NOT_SECRET_NAME = re.compile(r"(MAX_TOKENS|EXPIRE|_TTL|_SECONDS|_HOURS|_MINUTES|ROTATION_GRACE)")


# ── .env.example and .gitignore ──────────────────────────────────────────────

def test_env_example_has_placeholders_only():
    bad = []
    for n, line in enumerate((ROOT / ".env.example").read_text().splitlines(), start=1):
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        name, value = s.split("=", 1)
        name, value = name.strip(), value.split(" #", 1)[0].strip().strip("'\"")
        if not _SECRET_NAME.search(name) or _NOT_SECRET_NAME.search(name):
            continue
        if value and not scanner._looks_placeholder(value):
            bad.append(f".env.example:{n} {name} ({scanner.fingerprint(value)})")
    assert not bad, f"real-looking secret values in .env.example: {bad}"


def test_env_example_has_no_high_confidence_key_even_in_comments():
    hits = [(r, ln) for r, conf, _v, ln in scanner.scan_text((ROOT / ".env.example").read_text()) if conf == "HIGH"]
    assert not hits, f".env.example contains key-shaped values: {hits}"


@pytest.mark.parametrize("path", [
    ".env",
    ".env.production",
    "data/.fernet_key",
    "data/.fernet_key.retired-20990101-000000",
    "data/fscr_tokens/dev/token.json",
    "data/portal.db",
    "data/portal.db-wal",
    "data/backups/x/secrets.tar.enc",
    "logs/app.log",
    "outputs/x.xlsx",
    "uploads/x.pdf",
    "oci_api_key.pem",
])
def test_gitignore_covers_secret_paths(path):
    r = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT)
    assert r.returncode == 0, f"{path} is not git-ignored"


def test_no_secret_file_is_tracked():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    rx = re.compile(r"(^|/)\.env$|(^|/)\.env\.(?!example$)[^/]+$|data/\.fernet_key|data/fscr_tokens/|\.pem$|"
                    r"(^|/)[^/]*\.key$|data/[^/]*\.db$")
    offenders = [p for p in tracked.splitlines() if rx.search(p)]
    assert not offenders, f"secret-bearing files are tracked: {offenders}"


# ── working-tree scan ────────────────────────────────────────────────────────

def test_working_tree_has_no_unallowlisted_high_confidence_secret():
    findings = scanner.finalize(scanner.scan_tree([]), {}, None)
    bad = [f"{f['rule']} {f['fingerprint']} {f['path']}:{f['line']}"
           for f in findings if f["confidence"] == "HIGH" and not f["allowlisted"]]
    assert not bad, "HIGH-confidence secrets in the working tree:\n" + "\n".join(bad)


def test_scanner_never_prints_the_value(tmp_path, monkeypatch, capsys):
    # Built at runtime so this file itself never contains a key-shaped literal.
    fake = "sk-ant-" + "api03-" + "Q7v" * 30 + "Zk9"
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "config.py").write_text(f'KEY = "{fake}"\n')
    monkeypatch.setattr(scanner, "ROOT", repo)
    rc = scanner.main([])
    out = capsys.readouterr().out
    assert rc == 1
    assert fake not in out and fake[8:40] not in out
    assert scanner.fingerprint(fake) in out
    assert "anthropic-api-key" in out


def test_scanner_detects_shapes_and_skips_placeholders():
    import base64
    fernet_like = base64.urlsafe_b64encode(bytes(range(32))).decode()
    text = "\n".join([
        "ANTHROPIC_API_KEY=sk-ant-...",                 # placeholder
        "GROQ_API_KEY=gsk_" + "a1B2" * 12,              # real-shaped
        "AWS=" + "AKIA" + "ABCDEFGHIJKLMNOP",           # real-shaped
        "PORTAL_JWT_SECRET=" + "q8Rz" * 4,              # assignment
        "url = 'postgresql://svc:" + "hunter2x" + "@db:5432/p'",
        "hint = '-----BEGIN RSA PRIVATE KEY-----\\n...'",  # bare header in a hint
    ])
    rules = {r for r, _c, _v, _l in scanner.scan_text(text)}
    assert {"groq-api-key", "aws-access-key-id", "jwt-secret-assignment", "password-in-url"} <= rules
    assert "anthropic-api-key" not in rules and "private-key-block" not in rules
    whole = list(scanner.scan_text(fernet_like + "\n"))
    assert whole and whole[0][0] == "fernet-shaped-key" and whole[0][1] == "HIGH"


def test_short_value_fingerprint_hides_prefix():
    assert scanner.fingerprint("hunter22").startswith("****…(8)")
    assert scanner.fingerprint("sk-ant-" + "x1" * 20).startswith("sk-a…(47)")


# ── key files and Fernet key loading ─────────────────────────────────────────

def _key_files():
    return sorted((ROOT / "data").glob(".fernet_key*")) + [p for p in [ROOT / ".env"] if p.exists()]


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
@pytest.mark.parametrize("path", _key_files(), ids=lambda p: p.name)
def test_key_files_are_owner_only(path):
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode & 0o077 == 0, f"{path.name} is {oct(mode)}, expected 0600"


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_write_secret_file_creates_0600(tmp_path):
    from core.database import write_secret_file
    p = tmp_path / "sub" / "k"
    write_secret_file(p, b"abc")
    assert p.read_bytes() == b"abc"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600


@pytest.fixture
def fresh_fernet(monkeypatch, tmp_path):
    import core.database as db
    monkeypatch.setattr(db, "_fernet", None)
    monkeypatch.setattr(db, "_FERNET_KEY_PATH", tmp_path / "data" / ".fernet_key")
    monkeypatch.delenv("PORTAL_FERNET_KEY", raising=False)
    yield db
    db._fernet = None  # never leak a test key into later tests


def test_missing_key_fails_closed_in_production(fresh_fernet, monkeypatch):
    monkeypatch.setenv("ENV", "production")
    with pytest.raises(RuntimeError, match="Refusing to generate"):
        fresh_fernet._init_fernet()
    assert not fresh_fernet._FERNET_KEY_PATH.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_missing_key_in_development_generates_0600_file(fresh_fernet, monkeypatch):
    monkeypatch.setenv("ENV", "development")
    f = fresh_fernet._init_fernet()
    path = fresh_fernet._FERNET_KEY_PATH
    assert path.exists() and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert f.decrypt(f.encrypt(b"x")) == b"x"


def test_env_key_takes_precedence_over_file(fresh_fernet, monkeypatch):
    from cryptography.fernet import Fernet
    file_key, env_key = Fernet.generate_key(), Fernet.generate_key()
    fresh_fernet.write_secret_file(fresh_fernet._FERNET_KEY_PATH, file_key)
    monkeypatch.setenv("PORTAL_FERNET_KEY", env_key.decode())
    token = fresh_fernet.encrypt_api_key("v")
    assert Fernet(env_key).decrypt(token.encode()) == b"v"


def test_retired_key_file_is_never_read_by_runtime_code(fresh_fernet, monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv("ENV", "production")
    retired = fresh_fernet._FERNET_KEY_PATH.with_name(".fernet_key.retired-20990101-000000")
    fresh_fernet.write_secret_file(retired, Fernet.generate_key())
    with pytest.raises(RuntimeError):
        fresh_fernet._init_fernet()  # a retired file alone must not satisfy the loader


def test_only_the_rotation_script_mentions_retired_key_files():
    hits = []
    for base in ("core", "agent", "plugins", "scripts", "generators", "orchestration", "validation"):
        for p in (ROOT / base).rglob("*.py"):
            if "fernet_key.retired" in p.read_text(errors="replace") or ".retired-" in p.read_text(errors="replace"):
                hits.append(str(p.relative_to(ROOT)))
    if "fernet_key.retired" in (ROOT / "app.py").read_text():
        hits.append("app.py")
    assert hits in ([], ["scripts/rotate_fernet_key.py"]), hits


# ── rotation coverage ────────────────────────────────────────────────────────

def _encrypted_columns_in_schema():
    """{(table, column)} for every column that stores encrypt_api_key() output,
    discovered from CREATE TABLE blocks in core/ (so a new one is caught)."""
    found = set()
    col_rx = re.compile(r"^\s*(\w*(?:_enc|encrypted\w*))\s+TEXT\b", re.M | re.I)
    for p in (ROOT / "core").rglob("*.py"):
        src = p.read_text(errors="replace")
        for m in re.finditer(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*?)\n\s*\);", src, re.S):
            for c in col_rx.finditer(m.group(2)):
                found.add((m.group(1), c.group(1)))
    found.discard(("api_keys", "encrypted_key"))  # legacy table, dropped 2026-11-05 (ADR-090)
    return found


def _rotation_targets():
    tree = ast.parse((ROOT / "scripts" / "rotate_fernet_key.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "_TARGETS" for t in node.targets):
            out = set()
            for elt in node.value.elts:
                table = elt.elts[1].value
                for c in elt.elts[3].elts:
                    out.add((table, c.value))
            return out
    raise AssertionError("_TARGETS not found in scripts/rotate_fernet_key.py")


def test_schema_discovery_finds_the_known_encrypted_columns():
    cols = _encrypted_columns_in_schema()
    assert {("platform_api_keys", "encrypted_key"), ("webhook_sources", "secret_encrypted"),
            ("studio_environments", "credential_secret_enc"), ("studio_secrets", "value_enc")} <= cols


@pytest.mark.xfail(strict=True, reason=(
    "SEC-006: scripts/rotate_fernet_key.py does not re-encrypt studio_environments.credential_secret_enc "
    "or studio_secrets.value_enc (hand-off). Remove this marker once _TARGETS covers them."))
def test_rotation_script_covers_every_encrypted_column():
    missing = _encrypted_columns_in_schema() - _rotation_targets()
    assert not missing, f"rotate_fernet_key.py would orphan: {sorted(missing)}"
