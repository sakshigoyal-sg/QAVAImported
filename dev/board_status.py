#!/usr/bin/env python3
"""Write a compact, evidence-based status of both agents to the coordination board (STATUS.md).

    dev/board_status.py            # once
    dev/board_status.py --loop 60 --hours 3   # refresh every 60s, then stop

Process activity is read from the OS (ps/pgrep), git and file times, never from a task's Status field.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

BOARD = Path("/Users/shailesh.goyal/my-project/qava-coordination")
WT = Path("/Users/shailesh.goyal/my-project/qava-worktrees")
MAIN = Path("/Users/shailesh.goyal/my-project/oracle_test_framework")
WORKTREES = {"codex": WT / "codex-platform-stability", "claude": WT / "claude-oracle-intelligence",
             "integration": WT / "engineering-excellence", "develop": MAIN}


def sh(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True).stdout.strip()


def codex_procs():
    out = []
    for line in sh(["ps", "-axo", "pid=,etime=,pcpu=,stat=,command="]).splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5 or not parts[4].split()[0].endswith("/codex") or " exec " not in parts[4]:
            continue
        if True:
            pid, et, cpu, stat, cmd = parts
            m = re.search(r"-C (\S+)", cmd)
            out.append((pid, et, cpu, stat, m.group(1) if m else "?", re.search(r"-s (\S+)", cmd).group(1) if "-s " in cmd else "?"))
    return out


def tree(name, path):
    br = sh(["git", "branch", "--show-current"], path)
    head = sh(["git", "log", "-1", "--format=%h %s", ], path)[:90]
    dirty = [l for l in sh(["git", "status", "--short"], path).splitlines()]
    newest = ""
    ts = []
    for l in dirty:
        f = path / l[3:]
        if f.is_file():
            ts.append((f.stat().st_mtime, l[3:]))
    if ts:
        t, f = max(ts)
        newest = f"{datetime.fromtimestamp(t):%H:%M:%S} {f}"
    return br, head, dirty, newest


def task_lines():
    rows = []
    for f in sorted((BOARD / "tasks").glob("T-*.md")):
        txt = f.read_text()
        title = txt.splitlines()[0].lstrip("# ")[:70]
        m = re.search(r"Owner: ([^|\n]+)", txt)
        s = re.search(r"Status: ([^\n|]+)", txt)
        rows.append(f"| {title} | {(m.group(1) if m else '?').strip()} | {(s.group(1) if s else '?').strip()[:40]} |")
    return rows


def ledger():
    f = BOARD / "handoffs" / "bridge" / "ledger.jsonl"
    rows = []
    for ln in f.read_text().splitlines() if f.exists() else []:
        try:
            rows.append(json.loads(ln))
        except ValueError:
            pass
    return rows


def state_of(tool, running, rows, tasks_text):
    """One of: Running, Waiting for usage allowance, Interrupted, Blocked, Awaiting validation, Idle. Evidence first, declared status second."""
    mine = [r for r in rows if r.get("tool") == tool]
    if running:
        return "Running (OS process present)"
    if mine:
        r = mine[-1]
        if r["status"] == "usage_limit":
            return f"Waiting for usage allowance (last call {r['at']}, retry {r.get('retry_at') or 'unknown'})"
        if r["status"] in ("timeout", "failed"):
            return f"Interrupted (last call {r['at']}: {r['status']}, session {r.get('session') or 'unknown'})"
        if r["status"] == "ok" and r.get("write"):
            return "Awaiting validation (last write run finished; check diff and tests)"
    if "BLOCKED" in tasks_text.upper():
        return "Blocked (a task declares it)"
    return "Idle"


def usage_table(rows):
    agg = {}
    for r in rows:
        k = (r.get("task"), r.get("tool"), r.get("model") or "-", r.get("effort") or "-")
        a = agg.setdefault(k, [0, 0, 0, 0])
        a[0] += 1
        a[1] += r.get("seconds") or 0
        a[2] += r.get("tokens") or 0
        a[3] += r["status"] != "ok"
    out = ["| Task | Tool | Model | Effort | Calls | Not ok | Seconds | Tokens (reported) |", "|---|---|---|---|---|---|---|---|"]
    for (t, tool, m, e), (n, sec, tok, bad) in sorted(agg.items(), key=lambda x: str(x)):
        out.append(f"| {t} | {tool} | {m} | {e} | {n} | {bad} | {sec} | {tok or 'not reported'} |")
    return out


def render():
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    L = [f"# Live status (generated {now} by dev/board_status.py)", "",
         "Evidence comes from the OS and git, not from task fields. A Codex process that is not listed is not running.", "",
         "## Codex (OS processes)"]
    cp = codex_procs()
    rows = ledger()
    tt = "\n".join(r for r in task_lines())
    L.insert(2, f"**Codex state:** {state_of('codex', bool(cp), rows, tt)}  \n**Claude state:** {state_of('claude', False, rows, '')} (Claude work happens in the interactive session, not through the bridge)")
    L.insert(3, "")
    if cp:
        for pid, et, cpu, stat, cwd, sb in cp:
            L.append(f"- RUNNING pid {pid}, elapsed {et}, cpu {cpu}%, state {stat}, sandbox {sb}, cwd {cwd}")
    else:
        L.append("- No Codex exec process is running.")
    L += ["", "## Worktrees (git and file times)", "| Agent | Branch | HEAD | Uncommitted | Latest edit |", "|---|---|---|---|---|"]
    for k, p in WORKTREES.items():
        br, head, dirty, newest = tree(k, p)
        L.append(f"| {k} | {br} | {head} | {len(dirty)} files | {newest or '-'} |")
    L += ["", "## Codex uncommitted files"] + [f"- `{l}`" for l in sh(["git", "status", "--short"], WORKTREES['codex']).splitlines()[:15]]
    L += ["", "## Recent commits (since board creation, all branches)"]
    L += [f"- {l}" for l in sh(["git", "log", "--all", "--since=2026-12-01 08:55", "--format=%h %ad %d %s", "--date=format:%H:%M", "-12"], MAIN).splitlines()]
    L += ["", "## Usage by task, tool, model and effort (from the bridge ledger; Claude interactive usage is not in it)"] + usage_table(rows)
    L += ["", "## Tasks (declared, not proof of activity)", "| Task | Owner | Status |", "|---|---|---|"] + task_lines()
    L += ["", "## Handoffs", *[f"- {p.name}" for p in sorted((BOARD / "handoffs").glob("*.md"))]]
    ho = sorted((BOARD / "handoffs").glob("codex-to-claude*.md"))
    L.append("- Codex report: " + (ho[-1].name if ho else "not written yet"))
    L += ["", "## Where to look", f"- This file: {BOARD}/STATUS.md", f"- Tasks: {BOARD}/tasks/", f"- Handoffs: {BOARD}/handoffs/",
          f"- Bridge answers: {BOARD}/handoffs/bridge/", "- Codex sessions are persistent: ~/.codex/sessions rollout files; ids in ledger.jsonl; redacted events in evidence/bridge-events/; resume with dev/agent_bridge.py --resume <id>.",
          "- Live: `watch -n 30 cat " + str(BOARD) + "/STATUS.md` or `cd <codex worktree> && git status`."]
    (BOARD / "STATUS.md").write_text("\n".join(L) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, default=0)
    ap.add_argument("--hours", type=float, default=3)
    a = ap.parse_args()
    end = time.time() + a.hours * 3600
    while True:
        render()
        if not a.loop or time.time() > end:
            break
        time.sleep(a.loop)
