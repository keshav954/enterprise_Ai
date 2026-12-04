#!/usr/bin/env bash
set -e

echo "========================================================"
echo "      Enterprise AI Employee - Customer Launcher        "
echo "========================================================"
echo ""

# 1. Check Python installation
if ! command -v python3 &> /dev/null; then
    echo "[ERROR] python3 could not be found. Please install Python 3.10+."
    exit 1
fi

# 2. Check .env file
if [ ! -f ".env" ]; then
    echo "[INFO] No .env file found. Creating from .env.example..."
    cp .env.example .env
    echo "[ACTION REQUIRED] Please edit .env to configure your GEMINI_API_KEY."
    echo ""
fi

# 3. Check virtualenv
if [ ! -d ".venv" ]; then
    echo "[INFO] Creating virtual environment (.venv)..."
    python3 -m venv .venv
    source .venv/bin/activate
    echo "[INFO] Installing dependencies..."
    pip install -r requirements.txt
else
    source .venv/bin/activate
fi

# 4. Ensure APP_API_KEY exists in .env (generated once with secrets.token_urlsafe(32))
python3 -c "from pathlib import Path; from run import ensure_env_api_key; ensure_env_api_key(Path('.env'), Path('.env.example'))"

# 5. Resolve effective port from CLI args or .env/environment cleanly
APP_PORT=$(python3 -c "import sys; from run import parse_args; print(parse_args(sys.argv[1:]).port)" "$@")

# 6. Open browser
(
    sleep 3
    if command -v xdg-open &> /dev/null; then
        xdg-open "http://127.0.0.1:${APP_PORT}"
    elif command -v open &> /dev/null; then
        open "http://127.0.0.1:${APP_PORT}"
    fi
) &

# 7. Start Server (binds to 127.0.0.1 by default; pass --host/--port explicitly or configure in .env)
echo "[INFO] Starting Enterprise AI Employee server on http://127.0.0.1:${APP_PORT} ..."
python3 run.py "$@"
