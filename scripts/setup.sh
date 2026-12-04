#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VOICE=0
for arg in "$@"; do
  case "$arg" in
    --voice) VOICE=1 ;;
    *)
      echo "Unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required." >&2
  exit 1
fi
if ! command -v npm >/dev/null 2>&1; then
  echo "npm is required to install the frontend." >&2
  exit 1
fi

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi

STAMP=".venv/.requirements-stamp"
HASH="$(sha256sum backend/requirements.lock.txt | awk '{print $1}')"
if [[ ! -f "$STAMP" || "$(cat "$STAMP")" != "$HASH" ]]; then
  .venv/bin/pip install -r backend/requirements.lock.txt
  printf '%s\n' "$HASH" > "$STAMP"
fi

if [[ "$VOICE" == "1" ]]; then
  VOICE_STAMP=".venv/.requirements-voice-stamp"
  VOICE_HASH="$(sha256sum backend/requirements-voice.txt | awk '{print $1}')"
  if [[ ! -f "$VOICE_STAMP" || "$(cat "$VOICE_STAMP")" != "$VOICE_HASH" ]]; then
    .venv/bin/pip install -r backend/requirements-voice.txt
    printf '%s\n' "$VOICE_HASH" > "$VOICE_STAMP"
  fi
fi

if [[ ! -d frontend/node_modules ]]; then
  (cd frontend && npm ci)
fi
