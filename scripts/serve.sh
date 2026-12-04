#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"$ROOT/scripts/setup.sh"
cd "$ROOT"
(cd frontend && npm run build)

export PYTHONPATH="$ROOT/backend"
export NEXUS_HOST="${NEXUS_HOST:-127.0.0.1}"
export NEXUS_PORT="${NEXUS_PORT:-8787}"

exec .venv/bin/uvicorn app.main:create_app --factory --app-dir "$ROOT/backend" --host "$NEXUS_HOST" --port "$NEXUS_PORT"
