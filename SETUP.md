# InfoBeans QAVA — Setup Guide

> Step-by-step instructions for running the portal on **macOS** and **Windows** without any assistance.

---

## Before You Start

You need **GitLab access** to clone this repo. Contact your InfoBeans project lead to be added to the `inb-client-demo` group on `git.creatingwow.in`. Once added, use your InfoBeans GitLab username and password (or a personal access token) when prompted during the clone step.

---

## Prerequisites

| Requirement | Minimum version | How to install |
|---|---|---|
| Python | 3.10 (3.12 recommended) | See below |
| Git | any | macOS: `brew install git` · Windows: https://git-scm.com/download/win |

### Install Python

Python 3.9 is end-of-life and no longer supported: `requirements.txt` pins releases that need
Python 3.10 or newer. Python 3.12 is the version the test suite is run on.

**macOS**
```bash
# Option A — Homebrew (recommended)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python@3.12

# Option B — download the installer from https://python.org/downloads
```

**Windows**
1. Download the installer from https://python.org/downloads
2. Run the installer — **check "Add Python to PATH"** before clicking Install
3. Open a **new** Command Prompt and verify: `python --version`

---

## 1. Clone the Repository

```bash
# Mac / Windows (Git Bash or Command Prompt)
git clone https://git.creatingwow.in/inb-client-demo/erp-ai-testing.git
cd erp-ai-testing
```

Git will prompt for your GitLab username and password. If your organisation uses two-factor authentication, generate a **personal access token** at `https://git.creatingwow.in/-/profile/personal_access_tokens` (scope: `read_repository`) and use that as the password.

---

## 2. Create a Virtual Environment

**macOS / Linux**
```bash
# Use the 3.12 interpreter explicitly: on macOS plain `python3` can still be the system 3.9.
python3.12 -m venv .venv
source .venv/bin/activate
# Your prompt will show (.venv) when active
```

**Windows — Command Prompt**
```cmd
python -m venv .venv
.venv\Scripts\activate.bat
```

**Windows — PowerShell**
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
# If you get an execution policy error, run first:
# Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

---

## 3. Install Dependencies

```bash
pip install -r requirements.txt
```

This installs all AI provider SDKs, FastAPI, document parsers, and database libraries.
It takes 2–4 minutes on a fresh machine.

---

## 4. Configure Environment Variables

```bash
# Mac / Linux
cp .env.example .env

# Windows (Command Prompt)
copy .env.example .env

# Windows (PowerShell)
Copy-Item .env.example .env
```

Open `.env` in any text editor (Notepad on Windows, TextEdit/VS Code on Mac) and fill in the required values:

```
# Required — paste any long random string here (used to sign login tokens)
SECRET_KEY=your-secret-key-change-this

# Required — at least one AI provider key (you only need one)
ANTHROPIC_API_KEY=sk-ant-...       # https://console.anthropic.com
OPENAI_API_KEY=sk-...              # https://platform.openai.com
GROQ_API_KEY=gsk_...               # https://console.groq.com  (free tier available)
GOOGLE_API_KEY=AIza...             # https://aistudio.google.com

# Optional — leave all other values at their defaults
```

**Generating a SECRET_KEY** — run this once and paste the output into `.env`:

```bash
# Mac / Linux
python3 -c "import secrets; print(secrets.token_hex(32))"

# Windows
python -c "import secrets; print(secrets.token_hex(32))"
```

> **You only need one AI provider key to run the portal.** Groq has a free tier and works well for most use cases — sign up at https://console.groq.com and copy the key.

---

## 5. Create Required Directories

The server needs a few folders that are excluded from git.

**macOS / Linux**
```bash
mkdir -p outputs uploads
```

**Windows**
```cmd
mkdir outputs
mkdir uploads
```

---

## 6. Start the Server

**macOS / Linux**
```bash
python3 app.py
```

**Windows**
```cmd
python app.py
```

You should see output like:
```
INFO:     Started server process [12345]
INFO:     Uvicorn running on http://0.0.0.0:8000
```

Open your browser and go to: **http://localhost:8000**

---

## 7. Create Your First Account

1. Click **Register** on the portal login page
2. Enter your name, email, and a password
3. Log in with those credentials
4. On the home page, enter your AI provider API key in the **API Key** field
5. Select the matching provider from the dropdown

---

## Running the Autonomous Agent (Optional)

The agent runs in a separate terminal and monitors portal activity, evaluates test case quality, and enriches the knowledge base.

Open a second terminal, activate the virtual environment, then:

**macOS / Linux**
```bash
source .venv/bin/activate
python3 run_agent.py --mode manager
```

**Windows**
```cmd
.venv\Scripts\activate.bat
python run_agent.py --mode manager
```

The agent will connect to the portal using the `AGENT_PORTAL_EMAIL` and `AGENT_PORTAL_PASSWORD` set in your `.env`. Make sure those match an account you registered in step 7.

---

## Keeping the Server Running (Background)

If you want the server to keep running after you close the terminal:

**macOS / Linux** — use the watchdog scripts, which restart the process if it exits and rotate its log:
```bash
nohup bash start_server.sh > watchdog.log 2>&1 &
echo $! > server.pid          # the watchdog's process ID
# Automation Studio runs and schedules need the worker too:
nohup bash start_studio_worker.sh > studio_watchdog.log 2>&1 &
# To stop the portal later (this also stops the app it started):
kill $(cat server.pid)
```
The portal writes `app.log` (rotated by size: `LOG_MAX_MB`, default 50, keeping `LOG_BACKUP_COUNT`, default 10, older files). Neither script survives a reboot on its own.

**Production Linux hosts (OPS-016)** — install the systemd units in `deploy/systemd/` instead of using `nohup` by hand: they run the same watchdog scripts above (so the `WATCHDOG_*` backoff/restart behavior is unchanged), start at boot, and get restarted by systemd itself if the watchdog process ever dies outright.
```bash
sudo cp deploy/systemd/qava-portal.service deploy/systemd/qava-studio-worker.service /etc/systemd/system/
# edit WorkingDirectory/User in both files for the real deployment path and account first
sudo systemctl daemon-reload
sudo systemctl enable --now qava-portal qava-studio-worker
journalctl -u qava-portal -f   # tail logs
```

**Windows — using Start-Process (PowerShell)**
```powershell
Start-Process python -ArgumentList "app.py" -WindowStyle Hidden
```

Or install a proper Windows service wrapper like [NSSM](https://nssm.cc) for production.

---

## Updating to the Latest Version

```bash
# Pull the latest code
git pull origin develop

# Install any new dependencies
pip install -r requirements.txt

# Restart the server
```

---

## Troubleshooting

### `ModuleNotFoundError` on startup
The virtual environment is not active. Run the `activate` command from step 2 first.

### `Address already in use` / port 8000 conflict
Something else is using port 8000. Either stop that process or change the port:
```bash
# Mac / Linux
lsof -ti:8000 | xargs kill -9

# Windows
netstat -ano | findstr :8000
taskkill /PID <PID> /F
```

Or start the server on a different port:
```bash
python3 app.py --port 8080   # then visit http://localhost:8080
```

### API key errors / provider failures
- Double-check the key is correctly pasted in `.env` (no trailing spaces)
- The portal cascades through available providers automatically — having at least one valid key is enough
- Groq free-tier keys have a daily token limit; if you hit it, switch to a different provider in the UI

### `pip install` fails on Windows (`Microsoft Visual C++ required`)
Some packages need the C++ build tools. Install them from:
https://visualstudio.microsoft.com/visual-cpp-build-tools/
Select **"Desktop development with C++"** and retry.

### ChromaDB / vector store errors on first run
These are non-fatal — the copilot search degrades gracefully if ChromaDB hasn't been populated yet. The portal's core features (test generation, impact analysis, FDD, config review) do not require ChromaDB.

### Database migration errors after `git pull`
If you see SQLite errors after updating, the schema may have changed. The server auto-migrates on startup — just restart it.

If errors persist, **do not delete `data/portal.db`.** It holds far more than job history: the append-only audit log, Automation Studio tests and evidence index, configuration-platform records, the knowledge graph, release-cycle sign-offs and event leads. Deleting it cannot be undone. Instead:

1. Take a backup first: `python3 scripts/backup_portal_data.py --out <backup directory>` (see `python3 scripts/backup_portal_data.py --help`).
2. Keep the full error output from `app.log`. Failed schema steps are logged at ERROR as `Schema step <id> failed`, and the steps a database already carries are listed in its `schema_migrations` table.
3. If the upgrade cannot be completed, go back to the previous code version and restore the backup taken before the upgrade with `scripts/restore_portal_data.py` (runbook: `docs/operations/operational-readiness-assessment.md`, section 5).

---

## Environment Variable Reference

| Variable | Required | Default | Description |
|---|---|---|---|
| `SECRET_KEY` | Yes | — | JWT signing secret — set to any long random string |
| `ANTHROPIC_API_KEY` | One of these | — | Anthropic Claude API key |
| `OPENAI_API_KEY` | One of these | — | OpenAI API key |
| `GROQ_API_KEY` | One of these | — | Groq API key (free tier available) |
| `GOOGLE_API_KEY` | One of these | — | Google Gemini API key |
| `HOST` | No | `0.0.0.0` | Server bind address |
| `PORT` | No | `8000` | Server port |
| `DB_PATH` | No | `data/portal.db` | SQLite database path |
| `OUTPUT_DIR` | No | `outputs` | Generated file output directory |
| `UPLOAD_DIR` | No | `uploads` | Uploaded file staging directory |
| `AGENT_PORTAL_EMAIL` | Agent only | — | Portal account email for the autonomous agent |
| `AGENT_PORTAL_PASSWORD` | Agent only | — | Portal account password for the autonomous agent |

---

*InfoBeans QAVA — InfoBeans Technologies*
