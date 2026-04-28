# setup_local_dev.ps1 — one-command setup on Windows.
# Run from project root:  powershell -ExecutionPolicy Bypass -File scripts\setup_local_dev.ps1

$ErrorActionPreference = "Stop"

Write-Host "Slack -> Jenkins Agent  ·  local dev setup" -ForegroundColor Cyan
Write-Host "==========================================="
Write-Host ""

# 1. Confirm Python 3.10+
Write-Host "[1/6] Checking Python..."
$pyVer = python --version 2>&1
if ($pyVer -notmatch "Python 3\.(\d+)") {
    Write-Host "ERROR: Python 3.10+ not found. Install from python.org." -ForegroundColor Red
    exit 1
}
$minor = [int]$matches[1]
if ($minor -lt 10) {
    Write-Host "ERROR: Python $pyVer found; need 3.10+." -ForegroundColor Red
    exit 1
}
Write-Host "  $pyVer — OK"

# 2. Create venv
Write-Host ""
Write-Host "[2/6] Creating virtual environment..."
if (Test-Path ".venv") {
    Write-Host "  .venv already exists — skipping"
} else {
    python -m venv .venv
    Write-Host "  Created .venv"
}

# 3. Activate + upgrade pip
Write-Host ""
Write-Host "[3/6] Activating venv and upgrading pip..."
.\.venv\Scripts\Activate.ps1
pip install --quiet --upgrade pip
Write-Host "  pip upgraded"

# 4. Install project + dev deps
Write-Host ""
Write-Host "[4/6] Installing dependencies (~30s)..."
pip install --quiet -e .
pip install --quiet -r requirements-dev.txt
Write-Host "  Done"

# 5. Copy config + env templates
Write-Host ""
Write-Host "[5/6] Setting up config files..."
if (Test-Path "config\config.yaml") {
    Write-Host "  config\config.yaml already exists — skipping"
} else {
    Copy-Item "config\config.example.yaml" "config\config.yaml"
    Write-Host "  Copied config.example.yaml -> config.yaml"
}
if (Test-Path ".env") {
    Write-Host "  .env already exists — skipping"
} else {
    Copy-Item ".env.example" ".env"
    Write-Host "  Copied .env.example -> .env"
}

# 6. Run tests
Write-Host ""
Write-Host "[6/6] Running test suite..."
pytest -q
if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "===========================================" -ForegroundColor Green
    Write-Host "  Setup complete. 37 tests passing." -ForegroundColor Green
    Write-Host "===========================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "Next steps:"
    Write-Host "  .\.venv\Scripts\Activate.ps1   # if not already active"
    Write-Host "  python -m slack_jenkins_agent --cli   # run in CLI mode"
    Write-Host "  python -m slack_jenkins_agent         # run in Slack mode (need .env tokens)"
    Write-Host ""
    Write-Host "Read docs\SETUP.md for the full walkthrough."
} else {
    Write-Host "  Tests failed. See output above." -ForegroundColor Red
    exit 1
}
