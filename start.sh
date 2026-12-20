#!/usr/bin/env bash
# Options Lab - start script (macOS / Linux). Requires Python 3.10+.
set -e
cd "$(dirname "$0")/backend"
PY=${PYTHON:-python3}
if [ ! -d .venv ]; then
  echo "Creating virtual environment..."
  $PY -m venv .venv
  ./.venv/bin/pip install --upgrade pip >/dev/null
  ./.venv/bin/pip install -r requirements.txt
fi
PORT=${PORT:-8000}
echo "Options Lab running at http://127.0.0.1:$PORT  (Ctrl+C to stop)"
( sleep 2; command -v open >/dev/null && open "http://127.0.0.1:$PORT" || command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:$PORT" ) >/dev/null 2>&1 &
exec ./.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
