# Onboarding this project with Claude Code

Paste this whole file as your first message to Claude Code (in this folder) and it will set the project up for you. You can also just say "set this up" and point it at this file.

## What this is

**InfoBeans QAVA** — an Oracle Fusion AI testing/assurance platform. FastAPI backend (`app.py`), vanilla-JS SPA frontend (`static/`). Full architecture lives in `CLAUDE.md` at the repo root — Claude Code reads that automatically once you're inside the project.

## Step 0 — where your code comes from

You were handed a zip (`qava-portal-bootstrap.zip`) for a fast first look, but it is **not connected to git**. For anything beyond a quick read, get a real clone so you can pull updates going forward:

```bash
git clone https://git.creatingwow.in/inb-client-demo/erp-ai-testing.git
cd erp-ai-testing
git checkout develop-demo-reconcile   # ask whoever sent you this which branch to use day to day
```

You'll need to be added to the `inb-client-demo` group on `git.creatingwow.in` first — ask your InfoBeans project lead. If prompted for a password during clone/pull and your account uses 2FA, generate a personal access token (scope `read_repository`, or `write_repository` if you'll push) at `https://git.creatingwow.in/-/profile/personal_access_tokens` and use that instead of your password.

From then on, `git pull` in this folder gets you the latest.

## Prompt for Claude — initial install

> Once you're in the project folder (either the extracted zip, or a real git clone) in Claude Code, paste this:

```
Set up this project for local development. Specifically:
1. Read CLAUDE.md and SETUP.md so you understand the structure and the
   canonical setup steps — follow SETUP.md's steps exactly, don't improvise.
2. Create a Python virtualenv (.venv) and install requirements.txt into it.
3. Copy .env.example to .env if .env doesn't already exist.
4. Tell me exactly which keys in .env are required vs optional, and for the
   required ones, tell me where to get each one — don't invent placeholder
   values or ask me to paste secrets into chat; I'll edit .env myself.
5. Once I confirm .env is filled in, start the server with
   `python3 app.py` and confirm it's listening on port 8000
   (curl http://localhost:8000/health).
6. Tell me the demo login (check core/seed_accounts.py for the seeded
   accounts and their default passwords/env-var overrides) so I can log
   into the portal at http://localhost:8000/app.
Stop and ask me before running anything destructive or anything that needs
real credentials.
```

Claude will ask you for API keys as needed rather than guessing them — at minimum you need **one** working LLM provider key (Anthropic, OpenAI, or Groq) for most features to work; which ones are mandatory vs optional is explained in `.env.example`'s comments and `CLAUDE.md`'s Feature Flags table.

## Prompt for Claude — restart the app

The project typically runs under a watchdog (`start_server.sh`) that auto-restarts the server if it exits — so the right way to pick up a code change is to kill just the app process, not fight the watchdog with a second server. Paste this whenever you need the app relaunched:

```
Restart the portal server for me, the safe way:
1. Run `ps aux | grep -iE "start_server|app.py" | grep -v grep` first to see
   if a start_server.sh watchdog is supervising app.py.
2. If a watchdog IS running: kill only the app.py child process (not the
   watchdog itself), wait ~5s, then check `tail -4 watchdog.log` (should
   show one restart, then go quiet — not a repeating crash loop) and
   `lsof -iTCP:8000 -sTCP:LISTEN` (should show exactly one PID).
3. If NO watchdog is running: kill any process on port 8000, then start
   fresh with `nohup .venv/bin/python3 app.py > /tmp/oracle_ai_app.log 2>&1 &`.
4. Don't declare success from curl/health-check alone — confirm there's a
   single new process and the watchdog log (if present) isn't crash-looping.
If you're not sure which case applies, show me the ps output and ask before
killing anything.
```

If you ever see the app flapping (comes up, dies, comes up again every few seconds), that almost always means two processes are fighting for port 8000 — the prompt above is written specifically to avoid causing that.

## Known gotchas worth knowing up front

- Never commit `data/.fernet_key` or `data/portal.db` — both are gitignored on purpose (one's a secret, one's local runtime state).
- `develop` is the default branch for ongoing work; `main` only receives merges from `develop`. Don't push straight to `main`.
- Default test command is targeted, not the full suite: `.venv/bin/python3 -m pytest tests/test_<area>.py -q`. Only run `./dev/verify.py` (the full ~3 min gate) on request or before a merge to `main`.
