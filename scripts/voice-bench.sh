#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE="${NEXUS_URL:-http://127.0.0.1:8787}"
OLLAMA="${OLLAMA_URL:-http://127.0.0.1:11434}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="$ROOT/logs/voice-bench-$STAMP.json"
mkdir -p "$ROOT/logs"

if ! curl -sf --max-time 2 "$OLLAMA/api/tags" >/dev/null 2>&1; then
  echo "Ollama is not reachable at $OLLAMA. Start it first." >&2
  exit 1
fi

if ! curl -sf --max-time 2 "$BASE/api/v1/voice/status" >/tmp/nexus-voice-status.json 2>/dev/null; then
  echo "The NEXUS API is not reachable at $BASE." >&2
  exit 1
fi

ENABLED="$(python3 -c 'import json; print(str(json.load(open("/tmp/nexus-voice-status.json")).get("enabled", False)).lower())')"
if [[ "$ENABLED" != "true" ]]; then
  echo "Voice is disabled. Enable it on /voice before running the benchmark." >&2
  exit 1
fi

cat > "$OUT" <<EOF
{
  "created_at": "$STAMP",
  "base_url": "$BASE",
  "status": "manual_required",
  "note": "PERFORMANCE.md requires eight spoken utterances and three trials. This script does not download models, does not synthesize benchmark audio, and never calls ollama pull. Record the metrics with the Voice page latency fields, then replace this file with the medians.",
  "metrics": []
}
EOF

echo "Wrote $OUT"
echo "Speak the eight utterances in VOICE_UPGRADE/PERFORMANCE.md and record the medians."
