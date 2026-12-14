#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
export MPLCONFIGDIR="$PWD/.venv/matplotlib"
.venv/bin/python fetch_assets.py
.venv/bin/uvicorn vision:app --host 127.0.0.1 --port 8123 --no-access-log &
api=$!
trap 'kill "$api" 2>/dev/null || true' EXIT
for i in {1..60}; do
  kill -0 "$api"
  if curl -fs http://127.0.0.1:8123/events >/dev/null; then break; fi
  sleep 1
done
curl -fs http://127.0.0.1:8123/events >/dev/null
npm run "${1:-dev}" -- -H 127.0.0.1
