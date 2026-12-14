#!/usr/bin/env bash
# Starts LocalChat on http://localhost:8000 (macOS / Linux).
set -e
cd "$(dirname "$0")"

if ! command -v ollama >/dev/null 2>&1; then
  echo "Ollama is not installed. Download it from https://ollama.com/download and run this again."
  exit 1
fi

if ! curl -s http://localhost:11434/api/version >/dev/null; then
  echo "Starting Ollama..."
  (ollama serve >/dev/null 2>&1 &)
  sleep 3
fi

if [ ! -d .venv ]; then
  echo "Creating Python environment (first run only)..."
  python3 -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt
fi

echo "LocalChat is running at http://localhost:8000  (Ctrl+C to stop)"
(sleep 2 && (open http://localhost:8000 2>/dev/null || xdg-open http://localhost:8000 2>/dev/null)) &
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
