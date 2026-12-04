#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"$ROOT/scripts/setup.sh"
cd "$ROOT"

export PYTHONPATH="$ROOT/backend"
export NEXUS_HOST="${NEXUS_HOST:-127.0.0.1}"
export NEXUS_PORT="${NEXUS_PORT:-8787}"

.venv/bin/uvicorn app.main:create_app --factory --app-dir "$ROOT/backend" --host "$NEXUS_HOST" --port "$NEXUS_PORT" &
BACK_PID=$!
(cd "$ROOT/frontend" && npm run dev) &
FRONT_PID=$!

cleanup() {
  kill "$BACK_PID" "$FRONT_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
wait
