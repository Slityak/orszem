#!/usr/bin/env bash
# k6 terheléses teszt. Alapból a Compose-ban futó API ellen (make up után);
#   TARGET_ENV=k8s scripts/load.sh   → a kind cluster orszem-dev környezete ellen.
# Az eredmény: docs/evidence/k6-summary.json és k6-summary.txt
set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$ROOT"

if [[ "${TARGET_ENV:-compose}" == "k8s" ]]; then
  load_api_key
  port_forward orszem-api 18000 8000
  base="$API"; target="$IN_CLUSTER_TARGET"
else
  base="http://127.0.0.1:${API_PORT:-8000}"; target="http://demo-target:8000/"
  API_KEY="${ORSZEM_API_KEY:-${BOOTSTRAP_API_KEY:?töltsd be a .env-et (make load megteszi)}}"
fi

mkdir -p "$EVIDENCE_DIR"
{
  echo "k6 terheléses teszt – $(now) – cél: ${TARGET_ENV:-compose}, ${VUS:-20} VU, ${DURATION:-2m}"
  BASE_URL="$base" API_KEY="$API_KEY" MONITOR_TARGET_URL="$target" \
    SUMMARY_PATH="$EVIDENCE_DIR/k6-summary.json" \
    k6 run --quiet loadtest/api-load.js
} 2>&1 | tee "$EVIDENCE_DIR/k6-summary.txt"
