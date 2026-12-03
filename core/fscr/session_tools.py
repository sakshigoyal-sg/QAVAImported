"""
The enforcement boundary for an FSCR session (see core/fscr/__init__.py).

The session's LLM can act only through the four tools below. Every check is
deterministic and lives here, not in the prompt:

1. Router first. No SKILL.md may be loaded before
   router/implementation-router/SKILL.md, and after that only skills referenced
   by a SKILL.md already loaded in this session (by skill id, by path, or as a
   child folder of a loaded skill). This is how "the router chooses everything"
   is enforced without depending on FSCR's undocumented routing-state format.
2. A script runs only if it belongs to a loaded skill (its nearest ancestor
   SKILL.md was loaded) and is classified in core/fscr/script_classes.json.
   Unlisted scripts are side_effect.
3. side_effect calls never run from the session. They are recorded as a
   pending command (exact argv) and the session is told approval is required.
   QAVA runs that exact argv later through run_approved_command(), and only
   with a matching human execution approval (core/config_change.py).
4. Path jail: reads inside the FSCR checkout except other projects'
   workspaces; writes only inside this project's workspace; the token root
   is never readable. Auth and token flags are refused; --properties is
   injected by QAVA, never chosen by the session.
5. Subprocesses get a minimal environment (HOME = this environment's token
   home), a timeout, and redacted, truncated output.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

from core.fscr import paths
from core.fscr.registry import parse_front_matter

ROUTER_SKILL = "router/implementation-router/SKILL.md"
_ALWAYS_READABLE = {"AGENTS.md", "README.md", ROUTER_SKILL}
_SKILL_ID = re.compile(r"\b[a-z][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)+\b")
_SKILL_PATH = re.compile(r"\b((?:router|core|shared|pillars)/[a-z0-9/_-]+)")
MAX_READ_BYTES = 200_000
MAX_WRITE_BYTES = 2_000_000
MAX_OUTPUT_CHARS = 20_000
DEFAULT_TIMEOUT = 300

_REDACTIONS = [
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[REDACTED_JWT]"),
    (re.compile(r'(?i)("?(?:access_token|refresh_token|id_token|client_secret|code_verifier|password)"?\s*[:=]\s*)"?[^",\s}]+"?'),
     r'\1"[REDACTED]"'),
]

_CLASSES_PATH = Path(__file__).with_name("script_classes.json")


def redact(text: str) -> str:
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    return text


def load_script_classes(path: Optional[Path] = None) -> dict:
    return json.loads((path or _CLASSES_PATH).read_text(encoding="utf-8"))


class ToolRefused(Exception):
    """A tool call the boundary refuses. The message is returned to the
    session verbatim so the LLM can record the gap and stop, as FSCR's
    AGENTS.md requires."""


@dataclass
class PendingCommand:
    script: str
    args: List[str]
    operation: str
    argv_sha256: str
    workspace_files: Dict[str, str] = field(default_factory=dict)  # rel path -> sha256 of referenced workspace files

    def to_dict(self) -> dict:
        return {"script": self.script, "args": list(self.args), "operation": self.operation,
                "argv_sha256": self.argv_sha256, "workspace_files": dict(self.workspace_files)}


@dataclass
class SessionContext:
    project_id: int
    environment_id: int
    write_allowed: bool = False              # PROD environments: False always
    fscr_root: Path = field(default_factory=paths.fscr_root)
    python: Path = field(default_factory=paths.fscr_python)
    timeout: int = DEFAULT_TIMEOUT
    script_classes: dict = field(default_factory=load_script_classes)
    record: Callable[[str, dict], None] = lambda kind, payload: None
    on_side_effect: Callable[[PendingCommand], None] = lambda cmd: None
    runner: Optional[Callable[..., subprocess.CompletedProcess]] = None  # tests inject a fake
    router_loaded: bool = False
    loaded_skill_dirs: List[str] = field(default_factory=list)
    referenced_ids: Set[str] = field(default_factory=set)
    referenced_paths: Set[str] = field(default_factory=set)

    @property
    def workspace(self) -> Path:
        return self.fscr_root / "project" / paths.workspace_key(self.project_id)


# ── path jail ──────────────────────────────────────────────────────────────────

def _resolve(ctx: SessionContext, rel: str, base: Optional[Path] = None) -> Path:
    if not isinstance(rel, str) or not rel.strip() or "\x00" in rel:
        raise ToolRefused("invalid path")
    p = Path(rel)
    p = (p if p.is_absolute() else (base or ctx.fscr_root) / p).resolve()
    return p


def _check_readable(ctx: SessionContext, p: Path) -> None:
    root = ctx.fscr_root.resolve()
    token_root = paths.token_root()
    if p == token_root or token_root in p.parents:
        raise ToolRefused("the token directory is never readable")
    if p != root and root not in p.parents:
        raise ToolRefused("path is outside the FSCR checkout")
    rel = p.relative_to(root).parts
    if len(rel) >= 2 and rel[0] == "project" and rel[1] not in ("_template", "README.md", ".gitignore") \
            and rel[1] != paths.workspace_key(ctx.project_id):
        raise ToolRefused("another project's workspace is not readable")
    if p.name == "fusionEnv.properties":
        raise ToolRefused("environment properties are managed by QAVA, not the session")


def _check_writable(ctx: SessionContext, p: Path) -> None:
    ws = ctx.workspace.resolve()
    if p != ws and ws not in p.parents:
        raise ToolRefused("writes are allowed only inside this project's FSCR workspace")
    if p.name == "SKILL.md":
        raise ToolRefused("skill manifests cannot be written")


# ── routing chain ──────────────────────────────────────────────────────────────

def _rel(ctx: SessionContext, p: Path) -> str:
    return p.relative_to(ctx.fscr_root.resolve()).as_posix()


def _is_routed(ctx: SessionContext, skill_dir: str, skill_id: str) -> bool:
    if skill_dir in ctx.referenced_paths or skill_id in ctx.referenced_ids:
        return True
    return any(skill_dir.startswith(d + "/") for d in ctx.loaded_skill_dirs)


def _absorb_references(ctx: SessionContext, text: str, meta: dict) -> None:
    for key in ("depends_on", "uses_core"):
        for sid in meta.get(key) or []:
            ctx.referenced_ids.add(str(sid))
    if meta.get("parent_skill_id"):
        ctx.referenced_ids.add(str(meta["parent_skill_id"]))
    ctx.referenced_ids.update(_SKILL_ID.findall(text))
    for m in _SKILL_PATH.findall(text):
        ctx.referenced_paths.add(m.rstrip("/"))


def read_file(ctx: SessionContext, path: str) -> str:
    p = _resolve(ctx, path)
    _check_readable(ctx, p)
    if not p.is_file():
        raise ToolRefused(f"not a file: {path}")
    rel = _rel(ctx, p)
    if p.name == "SKILL.md":
        text = p.read_text(encoding="utf-8", errors="replace")
        meta = parse_front_matter(text) or {}
        skill_dir = _rel(ctx, p.parent)
        if rel == ROUTER_SKILL:
            ctx.router_loaded = True
        elif not ctx.router_loaded:
            raise ToolRefused("load router/implementation-router/SKILL.md first; it is the only entry point")
        elif not _is_routed(ctx, skill_dir, str(meta.get("skill_id") or "")):
            raise ToolRefused(f"skill {skill_dir} is not referenced by any skill loaded in this session")
        if skill_dir not in ctx.loaded_skill_dirs:
            ctx.loaded_skill_dirs.append(skill_dir)
        _absorb_references(ctx, text, meta)
        ctx.record("skill_loaded", {"skill_dir": skill_dir, "skill_id": meta.get("skill_id")})
        return text[:MAX_READ_BYTES]
    data = p.read_bytes()[:MAX_READ_BYTES]
    ctx.record("file_read", {"path": rel})
    return data.decode("utf-8", errors="replace")


def list_dir(ctx: SessionContext, path: str) -> List[str]:
    p = _resolve(ctx, path)
    _check_readable(ctx, p)
    if not p.is_dir():
        raise ToolRefused(f"not a directory: {path}")
    out = []
    for child in sorted(p.iterdir()):
        try:
            _check_readable(ctx, child.resolve())
        except ToolRefused:
            continue
        out.append(child.name + ("/" if child.is_dir() else ""))
    return out


def write_file(ctx: SessionContext, path: str, content: str) -> str:
    if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
        raise ToolRefused("content too large")
    p = _resolve(ctx, path, base=ctx.workspace)
    _check_writable(ctx, p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    ctx.record("file_written", {"path": _rel(ctx, p), "sha256": hashlib.sha256(content.encode()).hexdigest()})
    return f"wrote {_rel(ctx, p)}"


# ── scripts ────────────────────────────────────────────────────────────────────

def _owning_skill_dir(ctx: SessionContext, script: Path) -> Optional[str]:
    d = script.parent
    root = ctx.fscr_root.resolve()
    while d != root and root in d.parents:
        if (d / "SKILL.md").is_file():
            return _rel(ctx, d)
        d = d.parent
    return None


def _flag_names(args: List[str]) -> List[str]:
    return [a.split("=", 1)[0] for a in args if a.startswith("--")]


_FALSY = {"false", "0", "no", "off", "none"}


def _is_short_option(a: str) -> bool:
    """-x / -xVALUE, but not '-' (stdin), '--' or a negative number."""
    return len(a) > 1 and a[0] == "-" and a[1] != "-" and not a[1:].replace(".", "", 1).isdigit()


def _classification_flags(spec: dict, classes: dict) -> Set[str]:
    """Every flag whose exact spelling decides how a call is classified or whether
    it is allowed at all, for this script."""
    out = set(classes.get("global_deny_flags") or []) | {"--properties"}
    out |= set(spec.get("side_effect_if_flags") or []) | set(spec.get("preview_if_flags") or [])
    if spec.get("side_effect_if_method"):
        out.add("--method")
    return out


def _refuse_evasive_arguments(spec: dict, args: List[str], classes: dict) -> None:
    """The classifier matches flag names by exact spelling, but the FSCR scripts are
    argparse programs, and argparse also accepts: any unambiguous PREFIX of a long
    option (--approve-up for --approve-upload), a --no- negation of a boolean option
    (--no-dry-run), and any short alias (-X for --method). Each of those would reach
    the same behaviour while slipping past an exact-name check, so a session that
    uses them is refused instead of run. Applied to the scripts that have
    classification rules."""
    sensitive = _classification_flags(spec, classes)
    ruled = bool(spec.get("side_effect_if_flags") or spec.get("preview_if_flags")
                 or spec.get("side_effect_if_method") or spec.get("side_effect_if_subcommand"))
    for a in args:
        if a == "--":
            continue
        if ruled and _is_short_option(a):
            raise ToolRefused(f"short option {a!r} is not allowed for this script; use the full --long-option name")
        if not a.startswith("--"):
            continue
        name = a.split("=", 1)[0]
        bare = name[5:] if name.startswith("--no-") else None
        for s in sensitive:
            if name == s:
                continue
            if s.startswith(name) or (bare is not None and (s == "--" + bare or s.startswith("--" + bare))):
                raise ToolRefused(f"{name!r} is an abbreviation or negation of {s!r}; "
                                  "use the exact long option name, spelled in full")


def classify(script_rel: str, args: List[str], classes: dict) -> (str, str):
    """Return (class, operation). Unlisted scripts are side_effect."""
    spec = (classes.get("scripts") or {}).get(script_rel)
    if not spec:
        return "side_effect", "UNCLASSIFIED"
    cls = spec.get("class", "side_effect")
    op = spec.get("operation", "")
    flags = set(_flag_names(args))
    if flags & set(spec.get("side_effect_if_flags") or []):
        cls = "side_effect"
    # ANY positional token, not just the first: argparse accepts the sub-command after
    # a value-taking global option, and then positional[0] is that option's value.
    positional = [a for a in args if not a.startswith("-")]
    subcommands = set(spec.get("side_effect_if_subcommand") or [])
    if subcommands and any(p in subcommands for p in positional):
        cls = "side_effect"
    methods = {m.upper() for m in (spec.get("side_effect_if_method") or [])}
    if methods:
        method = "GET"
        for i, a in enumerate(args):
            if a == "--method" and i + 1 < len(args):
                method = args[i + 1]
            elif a.startswith("--method="):
                method = a.split("=", 1)[1]
        if method.upper() in methods:
            cls = "side_effect"
        # A write verb anywhere else on the command line (e.g. behind an alias the
        # parser above does not know) is treated the same way.
        for a in args:
            v = a.split("=", 1)[1] if (a.startswith("--") and "=" in a) else a
            if v.upper() in methods:
                cls = "side_effect"
    # --dry-run style demotion only counts when the flag is given bare and not
    # switched off (--dry-run=false, --dry-run false).
    demoting = set(spec.get("preview_if_flags") or [])
    if cls == "side_effect" and demoting:
        for i, a in enumerate(args):
            if a in demoting and not (i + 1 < len(args) and args[i + 1].lower() in _FALSY):
                cls = "preview"
                break
    return cls, op


def _accepts_properties(script: Path) -> bool:
    for f in [script, *script.parent.glob("*_common.py")]:
        try:
            if '"--properties"' in f.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            continue
    return False


def _validate_args(ctx: SessionContext, args: List[str]) -> Dict[str, str]:
    """Refuse auth/token/properties flags and any path argument outside the
    workspace or checkout. Returns {rel path: sha256} for workspace files the
    command references, so an approval can bind their exact bytes."""
    deny = set(ctx.script_classes.get("global_deny_flags") or []) | {"--properties"}
    bad = deny & set(_flag_names(args))
    if bad:
        raise ToolRefused(f"flags not allowed in a session: {sorted(bad)}")
    hashes: Dict[str, str] = {}
    ws = ctx.workspace.resolve()
    for a in args:
        value = a.split("=", 1)[1] if a.startswith("--") and "=" in a else a
        if a.startswith("-") and "=" not in a:
            continue
        # VAPT-042: a Windows-style path (backslashes) is a path too.
        value = value.replace("\\", "/")
        if "/" not in value and not value.endswith((".json", ".zip", ".dat", ".xlsx", ".csv")):
            continue
        p = Path(value)
        if p.is_absolute() and not p.parent.exists():
            continue  # a Fusion resource path such as /hcmRestApi/..., not a file
        p = (p if p.is_absolute() else ws / p).resolve()
        root = ctx.fscr_root.resolve()
        if p != ws and ws not in p.parents and root not in p.parents:
            raise ToolRefused(f"path argument outside the workspace: {value}")
        if ws not in p.parents and p != ws:
            # Inside the FSCR checkout but outside this project's workspace: acceptable only
            # as an existing INPUT (a template, a schema). A path that does not exist yet
            # would be an output file created in the shared checkout, and a skill manifest
            # or the router must never be a script argument at all.
            rel_parts = p.relative_to(root).parts if p != root else ()
            if not p.exists():
                raise ToolRefused(f"path argument outside the workspace must already exist: {value}")
            if p.name == "SKILL.md" or (rel_parts and rel_parts[0] in ("router", ".git")):
                raise ToolRefused(f"skill manifests, the router and git data cannot be script arguments: {value}")
        if p.is_file() and ws in p.parents:
            hashes[p.relative_to(ws).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def _argv_sha(script_rel: str, args: List[str]) -> str:
    return hashlib.sha256(json.dumps([script_rel, *args]).encode()).hexdigest()


def _execute(ctx: SessionContext, script: Path, args: List[str]) -> dict:
    argv = [str(ctx.python), str(script), *args]
    if _accepts_properties(script):
        argv += ["--properties", str(paths.properties_path(ctx.environment_id))]
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(paths.token_home(ctx.environment_id)),
        "LANG": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    run = ctx.runner or subprocess.run
    started = time.time()
    try:
        cp = run(argv, cwd=str(ctx.workspace), env=env, capture_output=True, text=True,
                 timeout=ctx.timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "timed_out": True, "stdout": "", "stderr": "timed out",
                "elapsed_s": round(time.time() - started, 1)}
    return {
        "exit_code": cp.returncode,
        "timed_out": False,
        "stdout": redact(cp.stdout or "")[-MAX_OUTPUT_CHARS:],
        "stderr": redact(cp.stderr or "")[-MAX_OUTPUT_CHARS:],
        "elapsed_s": round(time.time() - started, 1),
    }


def _script_path(ctx: SessionContext, script: str) -> Path:
    p = _resolve(ctx, script)
    _check_readable(ctx, p)
    rel = _rel(ctx, p)
    if not (p.is_file() and p.suffix == ".py" and "/scripts/" in "/" + rel):
        raise ToolRefused("only Python scripts under an FSCR skill's scripts/ folder may run")
    return p


def run_script(ctx: SessionContext, script: str, args: Optional[List[str]] = None) -> dict:
    """Session-facing. read/preview scripts run; side_effect scripts are
    recorded as a pending command and never run here."""
    args = [str(a) for a in (args or [])]
    p = _script_path(ctx, script)
    rel = _rel(ctx, p)
    owner = _owning_skill_dir(ctx, p)
    if not ctx.router_loaded or owner is None or owner not in ctx.loaded_skill_dirs:
        raise ToolRefused(f"{rel} does not belong to a skill loaded in this session")
    _refuse_evasive_arguments((ctx.script_classes.get("scripts") or {}).get(rel) or {}, args, ctx.script_classes)
    file_hashes = _validate_args(ctx, args)
    cls, op = classify(rel, args, ctx.script_classes)
    if cls == "side_effect":
        if not ctx.write_allowed:
            raise ToolRefused("this environment is read-only: no side-effect operation can be prepared or run")
        cmd = PendingCommand(script=rel, args=args, operation=op or "UNCLASSIFIED",
                             argv_sha256=_argv_sha(rel, args), workspace_files=file_hashes)
        ctx.record("side_effect_blocked", cmd.to_dict())
        ctx.on_side_effect(cmd)
        return {"status": "APPROVAL_REQUIRED",
                "message": ("This is a Fusion side effect. QAVA has recorded the exact command for a human "
                            "execution approval. Do not retry it, do not rephrase it, and do not answer the "
                            "approval yourself. Stop and report that approval is pending."),
                "argv_sha256": cmd.argv_sha256}
    result = _execute(ctx, p, args)
    ctx.record("script_run", {"script": rel, "args": args, "class": cls,
                              "exit_code": result["exit_code"], "timed_out": result["timed_out"]})
    return {"status": "RAN", "class": cls, **result}


def run_approved_command(ctx: SessionContext, cmd: PendingCommand) -> dict:
    """QAVA-facing only (core/config_execution.py). Re-checks that the command
    is the one approved: same argv hash and the same bytes in every referenced
    workspace file. The caller must already hold a valid execution approval."""
    if not ctx.write_allowed:
        raise ToolRefused("this environment is read-only")
    p = _script_path(ctx, cmd.script)
    if _argv_sha(cmd.script, cmd.args) != cmd.argv_sha256:
        raise ToolRefused("command does not match its approved hash")
    _refuse_evasive_arguments((ctx.script_classes.get("scripts") or {}).get(cmd.script) or {}, cmd.args,
                              ctx.script_classes)
    current = _validate_args(ctx, cmd.args)
    for rel, sha in cmd.workspace_files.items():
        if current.get(rel) != sha:
            raise ToolRefused(f"approved artifact changed or missing: {rel}")
    ctx.record("side_effect_started", {"script": cmd.script, "argv_sha256": cmd.argv_sha256})
    result = _execute(ctx, p, cmd.args)
    ctx.record("side_effect_finished", {"script": cmd.script, "argv_sha256": cmd.argv_sha256,
                                        "exit_code": result["exit_code"], "timed_out": result["timed_out"]})
    return result
