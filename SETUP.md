# Oracle Fusion AI Portal — Setup Guide

> Step-by-step instructions for running the portal on **macOS** and **Windows** without any assistance.

---

## Prerequisites

| Requirement | Minimum version | Check |
|---|---|---|
| Python | 3.9 | `python3 --version` (Mac) / `python --version` (Windows) |
| Git | any | `git --version` |

### Install Python

**macOS**
```bash
# Option A — Homebrew (recommended)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
brew install python@3.11

# Option B — download the installer from https://python.org/downloads
```

**Windows**
1. Download the installer from https://python.org/downloads
2. Run the installer — **check "Add Python to PATH"** before clicking Install
3. Open a new Command Prompt and verify: `python --version`

---

## 1. Clone the Repository

```bash
# Mac / Windows (Git Bash or Command Prompt)
git clone https://git.creatingwow.in/inb-client-demo/erp-ai-testing.git
cd erp-ai-testing
```

---

## 2. Create a Virtual Environment

**macOS / Linux**
```bash
python3 -m venv .venv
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

Open `.env` in any text editor and fill in the required values:

```
# Required — change this to any random string (used to sign JWTs)
SECRET_KEY=your-secret-key-change-this

# Required — at least one AI provider key
ANTHROPIC_API_KEY=sk-ant-...       # https://console.anthropic.com
OPENAI_API_KEY=sk-...              # https://platform.openai.com
GROQ_API_KEY=gsk_...               # https://console.groq.com  (free tier available)
GOOGLE_API_KEY=AIza...             # https://aistudio.google.com

# Optional — leave defaults for everything else
```

> **You only need one AI provider key to run the portal.** Groq has a free tier and works well for most use cases.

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

**macOS / Linux**
```bash
nohup python3 app.py > server.log 2>&1 &
echo $! > server.pid          # saves the process ID
# To stop it later:
kill $(cat server.pid)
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
If you see SQLite errors after updating, the schema may have changed. The server auto-migrates on startup — just restart it. If errors persist, delete `data/portal.db` (you will lose job history but not knowledge base entries) and restart.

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

*Oracle Fusion AI Portal — InfoBeans Technologies*
