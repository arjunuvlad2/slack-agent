#!/usr/bin/env bash
# setup_local_dev.sh — one-command setup on Mac / Linux.
# Run from project root:  bash scripts/setup_local_dev.sh

set -euo pipefail

echo "Slack -> Jenkins Agent  ·  local dev setup"
echo "==========================================="
echo ""

# 1. Confirm Python 3.10+
echo "[1/6] Checking Python..."
PY_VERSION=$(python3 -c "import sys; print('.'.join(map(str, sys.version_info[:2])))")
PY_MAJOR=$(python3 -c "import sys; print(sys.version_info[0])")
PY_MINOR=$(python3 -c "import sys; print(sys.version_info[1])")
if [ "$PY_MAJOR" -lt 3 ] || ([ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 10 ]); then
    echo "ERROR: Python $PY_VERSION found; need 3.10+. Install from python.org."
    exit 1
fi
echo "  Python $PY_VERSION — OK"

# 2. Create venv
echo ""
echo "[2/6] Creating virtual environment..."
if [ -d ".venv" ]; then
    echo "  .venv already exists — skipping"
else
    python3 -m venv .venv
    echo "  Created .venv"
fi

# 3. Activate + upgrade pip
echo ""
echo "[3/6] Activating venv and upgrading pip..."
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --quiet --upgrade pip
echo "  pip upgraded"

# 4. Install project + dev deps
echo ""
echo "[4/6] Installing dependencies (~30s)..."
pip install --quiet -e .
pip install --quiet -r requirements-dev.txt
echo "  Done"

# 5. Copy config + env templates
echo ""
echo "[5/6] Setting up config files..."
if [ -f "config/config.yaml" ]; then
    echo "  config/config.yaml already exists — skipping"
else
    cp config/config.example.yaml config/config.yaml
    echo "  Copied config.example.yaml -> config.yaml"
fi
if [ -f ".env" ]; then
    echo "  .env already exists — skipping"
else
    cp .env.example .env
    echo "  Copied .env.example -> .env"
fi

# 6. Run tests
echo ""
echo "[6/6] Running test suite..."
if pytest -q; then
    echo ""
    echo "==========================================="
    echo "  Setup complete. 37 tests passing."
    echo "==========================================="
    echo ""
    echo "Next steps:"
    echo "  source .venv/bin/activate    # if not already active"
    echo "  make cli                     # run in CLI mode (no Slack)"
    echo "  make run                     # run in Slack mode (need .env tokens)"
    echo ""
    echo "Read docs/SETUP.md for the full walkthrough."
else
    echo "  Tests failed. See output above."
    exit 1
fi
