#!/usr/bin/env python3
"""Check that skills, reviewer agents and path rules are well-formed and still point at things that exist.

A skill that cites a deleted file or a renamed function teaches the wrong thing to both Claude Code and Codex, so this
checks the cheap, objective part of "is it correct": frontmatter, size limits, every backticked repo path resolves, every rule
`paths:` glob matches something, reviewer agents declare a read-only `tools:` list, and (when it exists) the Codex mirror
`.agents/skills` is a verbatim copy of `.claude/skills` (`--sync` rewrites it; no text substitution is ever applied).

    python3 dev/check_skills.py            # report, exit 1 on any error
    python3 dev/check_skills.py --sync     # refresh .agents/skills from .claude/skills, then report
It cannot judge whether the advice is right; the Oracle-accuracy and code reviewers do that.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS, AGENTS, RULES, MIRROR = ROOT / ".claude/skills", ROOT / ".claude/agents", ROOT / ".claude/rules", ROOT / ".agents/skills"
PATH_RX = re.compile(r"`((?:app\.py|run_agent\.py|CLAUDE\.md|AGENTS\.md|(?:core|docs|data|scripts|tests|static|dev|agent|evaluation|validation|"
                     r"orchestration|generators|plugins|fusion_test_studio|knowledge_base|\.claude)/)[A-Za-z0-9_./\-]*[A-Za-z0-9_/])(?::\d+)?`")
READ_ONLY = {"Read", "Grep", "Glob"}
RUNTIME_ONLY = {"data/portal.db", "data/.fernet_key"}


def parse_front(text: str) -> tuple:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}, text
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm, text[m.end():]


def _controlled() -> list:
    """Paths the repository intentionally does not publish (data/oracle_knowledge/controlled_datasets.json)."""
    try:
        import json
        return [d["path"] for d in json.loads((ROOT / "data/oracle_knowledge/controlled_datasets.json").read_text())["datasets"]]
    except (OSError, ValueError, KeyError):
        return []


CONTROLLED = _controlled()
CONTROLLED_ABSENT: set = set()


def path_exists(p: str) -> bool:
    if any(c in p for c in "<>*{}$") or p.endswith("/"):
        return True  # placeholder / glob / directory mention: not checkable here
    if p in RUNTIME_ONLY:
        return True  # gitignored runtime file, absent from a fresh checkout
    if any(p == c or (c.endswith("/") and p.startswith(c)) for c in CONTROLLED) and not (ROOT / p).exists():
        CONTROLLED_ABSENT.add(p)  # cited, intentionally unpublished, reported below rather than silently accepted
        return True
    return (ROOT / p).exists() or (ROOT / (p + ".py")).exists() or bool(glob.glob(str(ROOT / p)))


def check() -> tuple:
    errors, notes = [], []
    for d in sorted(SKILLS.iterdir()):
        f = d / "SKILL.md"
        if not f.is_file():
            errors.append(f"{d.name}: no SKILL.md")
            continue
        text = f.read_text()
        fm, body = parse_front(text)
        if fm.get("name") != d.name:
            errors.append(f"{d.name}: frontmatter name {fm.get('name')!r} != directory")
        desc = fm.get("description", "")
        if not desc:
            errors.append(f"{d.name}: missing description")
        elif len(desc) > 1536:
            errors.append(f"{d.name}: description {len(desc)} chars > 1536")
        if len(text.splitlines()) > 500:
            errors.append(f"{d.name}: {len(text.splitlines())} lines > 500")
        for sub in d.glob("*.md"):
            for p in sorted(set(PATH_RX.findall(sub.read_text()))):
                if not path_exists(p):
                    errors.append(f"{d.name}/{sub.name}: cites missing path `{p}`")
    for f in sorted(AGENTS.glob("*.md")):
        fm, _ = parse_front(f.read_text())
        tools = {t.strip() for t in fm.get("tools", "").split(",") if t.strip()}
        if not tools:
            errors.append(f"agent {f.stem}: no explicit tools list")
        elif f.stem.endswith("reviewer") or f.stem == "silent-failure-hunter":
            if not tools <= READ_ONLY:
                errors.append(f"agent {f.stem}: reviewer has non-read-only tools {sorted(tools - READ_ONLY)}")
        for p in sorted(set(PATH_RX.findall(f.read_text()))):
            if not path_exists(p):
                errors.append(f"agent {f.stem}: cites missing path `{p}`")
    for f in sorted(RULES.glob("*.md")):
        text = f.read_text()
        fm_block = re.match(r"---\n(.*?)\n---\n", text, re.S)
        globs = re.findall(r'^\s*-\s*"?([^"\n]+)"?\s*$', fm_block.group(1), re.M) if fm_block else []
        for g in globs:
            if not glob.glob(str(ROOT / g), recursive=True):
                errors.append(f"rule {f.stem}: paths glob `{g}` matches nothing")
        for p in sorted(set(PATH_RX.findall(text))):
            if not path_exists(p):
                errors.append(f"rule {f.stem}: cites missing path `{p}`")
    if MIRROR.exists():
        for d in sorted(SKILLS.iterdir()):
            m = MIRROR / d.name / "SKILL.md"
            if not m.exists():
                errors.append(f"codex mirror: {d.name} missing")
            elif m.read_text() != (d / "SKILL.md").read_text():
                errors.append(f"codex mirror: {d.name} differs from .claude/skills (run --sync)")
        extra = {p.name for p in MIRROR.iterdir() if p.is_dir()} - {d.name for d in SKILLS.iterdir()}
        errors += [f"codex mirror: stale skill {n} not in .claude/skills" for n in sorted(extra)]
    else:
        notes.append("no .agents/skills mirror (Codex reads .claude/skills directly per AGENTS.md)")
    if CONTROLLED_ABSENT:
        notes.append(f"{len(CONTROLLED_ABSENT)} cited path(s) are controlled datasets not present in this checkout (controlled_datasets.json): " + ", ".join(sorted(CONTROLLED_ABSENT)))
    return errors, notes


def sync() -> bool:
    """Returns True when the mirror is the canonical symlink (a verified no-op); raises SystemExit on any other symlink."""
    if MIRROR.is_symlink():
        if MIRROR.resolve() == SKILLS.resolve():
            print("note: .agents/skills is the canonical symlink to .claude/skills; nothing to sync")
            return True
        raise SystemExit(f"refusing to sync: .agents/skills is a symlink to {os.readlink(MIRROR)}, expected ../.claude/skills")
    MIRROR.mkdir(parents=True, exist_ok=True)
    keep = {d.name for d in SKILLS.iterdir() if d.is_dir()}
    for d in SKILLS.iterdir():
        if d.is_dir():
            shutil.copytree(d, MIRROR / d.name, dirs_exist_ok=True)
    for old in MIRROR.iterdir():
        if old.is_dir() and old.name not in keep:
            print(f"stale mirror skill left in place (not deleted): {old.name}")
    return False


if __name__ == "__main__":
    if "--sync" in sys.argv:
        sync()
    errs, notes = check()
    for n in notes:
        print("note:", n)
    for e in errs:
        print("ERROR:", e)
    print(f"{len(errs)} problem(s) in {len(list(SKILLS.iterdir()))} skills, {len(list(AGENTS.glob('*.md')))} agents, {len(list(RULES.glob('*.md')))} rules")
    sys.exit(1 if errs else 0)
