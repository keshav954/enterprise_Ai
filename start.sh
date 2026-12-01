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

# 4. Open browser
(
    sleep 3
    if command -v xdg-open &> /dev/null; then
        xdg-open "http://localhost:8000"
    elif command -v open &> /dev/null; then
        open "http://localhost:8000"
    fi
) &

# 5. Start Server
echo "[INFO] Starting Enterprise AI Employee server on http://localhost:8000 ..."
python3 run.py --host 0.0.0.0 --port 8000
