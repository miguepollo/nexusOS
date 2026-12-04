#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MODELS="$ROOT/data/voice/models"
YES=0
PRINT=0
QUALITY=0
LIGHTWEIGHT=0

for arg in "$@"; do
  case "$arg" in
    --yes) YES=1 ;;
    --print) PRINT=1 ;;
    --quality) QUALITY=1 ;;
    --lightweight) LIGHTWEIGHT=1 ;;
    -h|--help)
      echo "Usage: scripts/voice-models.sh [--yes] [--print] [--quality] [--lightweight]"
      echo "Downloads model files only when --yes is passed."
      exit 0
      ;;
    *)
      echo "Unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done

SILERO_URL="https://github.com/snakers4/silero-vad/raw/v6.2/src/silero_vad/data/silero_vad.onnx"
PIPER_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/es/es_ES/davefx/medium"
PIPER_ONNX="$PIPER_BASE/es_ES-davefx-medium.onnx"
PIPER_JSON="$PIPER_BASE/es_ES-davefx-medium.onnx.json"
WHISPER_SMALL="https://huggingface.co/Systran/faster-whisper-small/resolve/main"
WHISPER_BASE="https://huggingface.co/Systran/faster-whisper-base/resolve/main"
WHISPER_TURBO="https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo/resolve/main"

if [[ "$PRINT" == "1" ]]; then
  cat <<EOF
Planner:
  ollama pull qwen3:4b
  ollama pull qwen2.5:3b
Optional planner:
  ollama pull qwen3:1.7b
  ollama pull qwen2.5:7b
VAD:
  $SILERO_URL
  -> $MODELS/vad/silero_vad.onnx
STT small:
  $WHISPER_SMALL/config.json
  $WHISPER_SMALL/model.bin
  $WHISPER_SMALL/tokenizer.json
  $WHISPER_SMALL/vocabulary.txt
  -> $MODELS/stt/small/
STT base:
  $WHISPER_BASE/... -> $MODELS/stt/base/
STT large-v3-turbo:
  $WHISPER_TURBO/... -> $MODELS/stt/large-v3-turbo/
TTS:
  $PIPER_ONNX
  $PIPER_JSON
  -> $MODELS/tts/
Wake:
  data/voice/models/wake/nexus.onnx is trained by the user. It is never downloaded here.
EOF
  exit 0
fi

if [[ "$YES" != "1" ]]; then
  echo "Refusing to download voice models without --yes." >&2
  echo "Run scripts/voice-models.sh --print to see the URLs. No network was contacted." >&2
  exit 2
fi

if ! command -v curl >/dev/null 2>&1; then
  echo "curl is required to download model files." >&2
  exit 1
fi
if ! command -v ollama >/dev/null 2>&1; then
  echo "The ollama client is required for planner models." >&2
  exit 1
fi

mkdir -p "$MODELS/vad" "$MODELS/tts" "$MODELS/stt/small" "$MODELS/stt/base" "$MODELS/stt/large-v3-turbo"

fetch() {
  local url="$1"
  local destination="$2"
  if [[ -s "$destination" ]]; then
    echo "Already present: $destination"
    return
  fi
  echo "Downloading $url"
  curl -fL --retry 3 --create-dirs -o "$destination" "$url"
  echo "  $(wc -c < "$destination") bytes"
}

fetch "$SILERO_URL" "$MODELS/vad/silero_vad.onnx"
fetch "$PIPER_ONNX" "$MODELS/tts/es_ES-davefx-medium.onnx"
fetch "$PIPER_JSON" "$MODELS/tts/es_ES-davefx-medium.onnx.json"

fetch_whisper() {
  local base="$1"
  local destination="$2"
  for name in config.json model.bin tokenizer.json vocabulary.txt; do
    fetch "$base/$name" "$destination/$name"
  done
}

fetch_whisper "$WHISPER_SMALL" "$MODELS/stt/small"

if [[ "$LIGHTWEIGHT" == "1" ]]; then
  fetch_whisper "$WHISPER_BASE" "$MODELS/stt/base"
fi
if [[ "$QUALITY" == "1" ]]; then
  fetch_whisper "$WHISPER_TURBO" "$MODELS/stt/large-v3-turbo"
fi

echo "Pulling planner models with the local Ollama client."
ollama pull qwen3:4b
ollama pull qwen2.5:3b
if [[ "$LIGHTWEIGHT" == "1" ]]; then
  ollama pull qwen3:1.7b
fi
if [[ "$QUALITY" == "1" ]]; then
  ollama pull qwen2.5:7b
fi

echo "Voice model files are under $MODELS."
echo "The wake model data/voice/models/wake/nexus.onnx is not downloaded."
