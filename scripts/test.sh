#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
"$ROOT/scripts/setup.sh"
cd "$ROOT/backend"
"$ROOT/.venv/bin/python" -m pytest
cd "$ROOT/frontend"
npx tsc --noEmit
