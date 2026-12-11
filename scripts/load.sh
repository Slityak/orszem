#!/usr/bin/env bash
# k6 terheléses teszt.
#   scripts/load.sh                  → a Compose-ban futó API ellen (make up után), helyi k6-tal
#   TARGET_ENV=k8s scripts/load.sh   → a clusterben, k6 podból a Service ellen (NS=orszem-dev|orszem-prod)
# K8s-ben szándékosan NEM port-forwardon át mérünk: az egyetlen podra kötne (nincs
# terheléselosztás), és maga is szűk keresztmetszet.
# Eredmény: docs/evidence/k6-summary[-<környezet>].json és .txt
set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$ROOT"
mkdir -p "$EVIDENCE_DIR"
K6_IMAGE="grafana/k6:1.5.0"

if [[ "${TARGET_ENV:-compose}" == "k8s" ]]; then
  load_api_key
  name="k6-summary-${NS#orszem-}"
  # A tesztmonitor intervalluma a környezet minimuma (devben 1 s, prodban 10 s).
  interval="$(kubectl -n "$NS" get configmap orszem-config -o jsonpath='{.data.MIN_INTERVAL_SECONDS}')"
  set +e
  {
    echo "k6 terheléses teszt – $(now) – cél: $NS (clusteren belülről), ${VUS:-20} VU, ${DURATION:-2m}"
    kubectl -n "$NS" get deploy orszem-api -o jsonpath='API: {.status.readyReplicas} replika, CPU-limit {.spec.template.spec.containers[0].resources.limits.cpu}{"\n"}'
    kubectl -n "$NS" delete pod k6-load --ignore-not-found >/dev/null
    # A szkript a stdin-en megy be; az összegzés JSON-ját jelölők között a stdout-ra írjuk.
    kubectl -n "$NS" run k6-load --image="$K6_IMAGE" --restart=Never --rm -i --quiet \
      --env="BASE_URL=http://orszem-api:8000" --env="API_KEY=$API_KEY" \
      --env="MONITOR_TARGET_URL=$IN_CLUSTER_TARGET" --env="SUMMARY_PATH=stdout-json" \
      --env="VUS=${VUS:-20}" --env="DURATION=${DURATION:-2m}" --env="INTERVAL=$interval" \
      -- run --quiet - < loadtest/api-load.js
  } 2>&1 | tee "$EVIDENCE_DIR/$name.raw"
  status=${PIPESTATUS[0]}
  set -e
  sed -n '/^-----BEGIN K6 JSON-----$/,/^-----END K6 JSON-----$/p' "$EVIDENCE_DIR/$name.raw" | sed '1d;$d' > "$EVIDENCE_DIR/$name.json"
  sed '/^-----BEGIN K6 JSON-----$/,/^-----END K6 JSON-----$/d' "$EVIDENCE_DIR/$name.raw" > "$EVIDENCE_DIR/$name.txt"
  rm -f "$EVIDENCE_DIR/$name.raw"
  exit "$status"
fi

API_KEY="${ORSZEM_API_KEY:-${BOOTSTRAP_API_KEY:?töltsd be a .env-et (make load megteszi)}}"
{
  echo "k6 terheléses teszt – $(now) – cél: compose, ${VUS:-20} VU, ${DURATION:-2m}"
  BASE_URL="http://127.0.0.1:${API_PORT:-8000}" API_KEY="$API_KEY" \
    MONITOR_TARGET_URL="http://demo-target:8000/" SUMMARY_PATH="$EVIDENCE_DIR/k6-summary.json" \
    k6 run --quiet loadtest/api-load.js
} 2>&1 | tee "$EVIDENCE_DIR/k6-summary.txt"
