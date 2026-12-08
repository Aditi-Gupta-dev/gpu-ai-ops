#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN=".venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  if [ -x ".venv/Scripts/python.exe" ]; then
    PYTHON_BIN=".venv/Scripts/python.exe"
  else
    PYTHON_BIN="python"
  fi
fi

echo "[1/3] Ensuring trained ML models are cached..."
"$PYTHON_BIN" scripts/train_models.py

echo "[2/3] Starting FastAPI backend + Autonomous Multi-Agent Engine on :8000..."
"$PYTHON_BIN" -m uvicorn backend.api.main:app --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!

cleanup() {
  kill "$BACKEND_PID" 2>/dev/null || true
}
trap cleanup EXIT

echo "[3/3] Starting React Vite frontend on :5173..."
cd frontend
npm run dev
