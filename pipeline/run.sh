#!/usr/bin/env bash
# pipeline/run.sh — Process all CCTV clips and emit structured events
# Usage: bash pipeline/run.sh [--api-url http://localhost:8000]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

CLIPS_DIR="${PROJECT_ROOT}/dataset"
LAYOUT="${PROJECT_ROOT}/data/store_layout.json"
OUTPUT="${PROJECT_ROOT}/outputs/events.jsonl"
API_URL=""

# Parse optional --api-url argument
while [[ $# -gt 0 ]]; do
  case "$1" in
    --api-url) API_URL="$2"; shift 2 ;;
    *) echo "Unknown arg: $1"; exit 1 ;;
  esac
done

echo "[run.sh] Clips:   $CLIPS_DIR"
echo "[run.sh] Layout:  $LAYOUT"
echo "[run.sh] Output:  $OUTPUT"

cd "$PROJECT_ROOT"

if [[ -n "$API_URL" ]]; then
  python run_pipeline.py \
    --clips-dir "$CLIPS_DIR" \
    --layout "$LAYOUT" \
    --output "$OUTPUT" \
    --api-url "$API_URL"
else
  python run_pipeline.py \
    --clips-dir "$CLIPS_DIR" \
    --layout "$LAYOUT" \
    --output "$OUTPUT"
fi

echo "[run.sh] Done. Events written to $OUTPUT"
