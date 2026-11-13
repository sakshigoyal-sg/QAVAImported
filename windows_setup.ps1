# InfoBeans QAVA + Fusion Test Studio — Windows setup installer
#
# Run this from PowerShell in the project's root folder (the folder that
# contains this file, app.py, and fusion_test_studio\). Double-click
# windows_setup.bat instead if you'd rather not open PowerShell yourself.
#
# What this does:
#   1. Installs Python 3.11 and Node.js LTS via winget if they're missing
#   2. Creates a .venv and installs the main portal's + fusion_test_studio's
#      Python dependencies
#   3. Installs Playwright's browser binaries (chromium/firefox/webkit) for
#      fusion_test_studio's record/playback engine
#   4. Copies .env.example -> .env and generates a PORTAL_JWT_SECRET (you still
#      paste in your own AI provider key + FUSION_STUDIO_API_KEYS by hand --
#      see the printed instructions at the end)
#   5. Creates the outputs/uploads folders the server expects
#   6. Installs the Claude Code CLI (npm) so you can `claude` to log in
#
# Safe to re-run -- every step skips itself if already done.

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Warn($msg) { Write-Host "    ! $msg" -ForegroundColor Yellow }
function Write-Ok($msg)   { Write-Host "    $msg" -ForegroundColor Green }

function Test-Command($name) {
    return [bool](Get-Command $name -ErrorAction SilentlyContinue)
}

function Refresh-Path {
    # winget-installed tools land on PATH only in a *new* shell -- pull the
    # freshly-updated machine+user PATH into this running session instead
    # of forcing a restart between every step.
    $machine = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $user    = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

# ── 1. Python ──────────────────────────────────────────────────────────────
Write-Step "Checking Python"
if (Test-Command "python") {
    $pyVersion = (python --version) 2>&1
    Write-Ok "Found $pyVersion"
} else {
    if (Test-Command "winget") {
        Write-Warn "Python not found -- installing Python 3.11 via winget"
        winget install -e --id Python.Python.3.11 --accept-source-agreements --accept-package-agreements
        Refresh-Path
    } else {
        Write-Warn "Python not found and winget is unavailable."
        Write-Warn "Install Python 3.11+ from https://python.org/downloads (check 'Add Python to PATH'), then re-run this script."
        exit 1
    }
}

# ── 2. Node.js (for the Claude Code CLI) ─────────────────────────────────────
Write-Step "Checking Node.js"
if (Test-Command "node") {
    Write-Ok "Found $(node --version)"
} else {
    if (Test-Command "winget") {
        Write-Warn "Node.js not found -- installing the LTS release via winget"
        winget install -e --id OpenJS.NodeJS.LTS --accept-source-agreements --accept-package-agreements
        Refresh-Path
    } else {
        Write-Warn "Node.js not found and winget is unavailable."
        Write-Warn "Install it from https://nodejs.org (LTS), then re-run this script."
    }
}

# ── 3. Python virtual environment + dependencies ─────────────────────────────
Write-Step "Creating the virtual environment (.venv)"
if (-not (Test-Path ".venv")) {
    python -m venv .venv
    Write-Ok "Created .venv"
} else {
    Write-Ok ".venv already exists"
}
$venvPython = Join-Path $root ".venv\Scripts\python.exe"
$venvPip    = Join-Path $root ".venv\Scripts\pip.exe"

Write-Step "Installing the main portal's Python dependencies (2-4 minutes)"
& $venvPython -m pip install --upgrade pip | Out-Null
& $venvPip install -r requirements.txt

Write-Step "Installing fusion_test_studio's Python dependencies"
& $venvPip install -r fusion_test_studio\requirements.txt

Write-Step "Installing Playwright's browser binaries (chromium, firefox, webkit)"
& $venvPython -m playwright install chromium firefox webkit

# ── 4. .env ───────────────────────────────────────────────────────────────
Write-Step "Setting up .env"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    $secret = & $venvPython -c "import secrets; print(secrets.token_hex(32))"
    # core/auth.py reads PORTAL_JWT_SECRET (this used to write SECRET_KEY,
    # which nothing reads, so Windows installs ran on a throwaway JWT key).
    # .env.example ships it commented out, so uncomment-and-set, or append.
    $envLines = Get-Content ".env"
    if ($envLines -match '^#?\s*PORTAL_JWT_SECRET=') {
        $envLines = $envLines -replace '^#?\s*PORTAL_JWT_SECRET=.*', "PORTAL_JWT_SECRET=$secret"
    } else {
        $envLines += "PORTAL_JWT_SECRET=$secret"
    }
    $envLines | Set-Content ".env"
    Write-Ok "Created .env with a generated PORTAL_JWT_SECRET"
    Write-Warn "You still need to open .env and paste in at least one AI provider key (ANTHROPIC_API_KEY, GROQ_API_KEY, etc.)"
} else {
    Write-Ok ".env already exists -- left untouched"
}

# ── 5. Required folders ──────────────────────────────────────────────────────
Write-Step "Creating required folders"
foreach ($dir in @("outputs", "uploads")) {
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
}
Write-Ok "outputs\ and uploads\ ready"

# ── 6. Claude Code CLI ────────────────────────────────────────────────────────
Write-Step "Installing the Claude Code CLI"
if (Test-Command "npm") {
    if (Test-Command "claude") {
        Write-Ok "Claude Code CLI already installed ($(claude --version 2>$null))"
    } else {
        npm install -g @anthropic-ai/claude-code
        Refresh-Path
        Write-Ok "Claude Code CLI installed"
    }
} else {
    Write-Warn "npm not found -- skipping Claude Code CLI install. Install Node.js, then run: npm install -g @anthropic-ai/claude-code"
}

# ── Done ──────────────────────────────────────────────────────────────────
Write-Host "`n==================== Setup complete ====================" -ForegroundColor Green
Write-Host @"

Next steps:

  1. Log in to Claude Code (opens a browser to authenticate):
       claude

  2. Add at least one AI provider key to .env, e.g.:
       notepad .env
     (Groq has a free tier: https://console.groq.com)

  3. Start the main portal:
       .venv\Scripts\Activate.ps1
       python app.py
     Then open http://localhost:8000

  4. Start Fusion Test Studio (separate terminal), after setting your own
     API keys (do not reuse the sample below outside local dev):
       .venv\Scripts\Activate.ps1
       `$env:FUSION_STUDIO_DB="`$env:TEMP\fusion-test-studio-dev.db"
       `$env:FUSION_STUDIO_ALLOWED_HOSTS="example.com"
       `$env:FUSION_STUDIO_API_KEYS="dev-local-key:admin:dev-user"
       uvicorn fusion_test_studio.api:app --port 8090
     Then open http://localhost:8090
     (or just run: fusion_test_studio\dev_server.ps1)

"@
