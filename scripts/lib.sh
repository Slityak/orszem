#!/usr/bin/env bash
# Közös segédfüggvények a gyakorlat- és bizonyítékgyűjtő szkriptekhez.
# A szkriptek alapból a kind cluster orszem-dev környezete ellen futnak.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="$ROOT/.tools/bin:$PATH"
export KUBECONFIG="${KUBECONFIG:-$ROOT/infra/tofu/kubeconfig}"
NS="${NS:-orszem-dev}"
EVIDENCE_DIR="$ROOT/docs/evidence"
PF_PIDS=()

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
epoch() { date +%s.%N; }
log() { printf '[%s] %s\n' "$(now)" "$*"; }
step() { printf '\n=== %s ===\n' "$*"; }

# A kimenet egyszerre megy a terminálra és a bizonyítékfájlba.
record_to() {
  mkdir -p "$EVIDENCE_DIR"
  exec > >(tee "$EVIDENCE_DIR/$1") 2>&1
  log "szkript: $(basename "$0"), környezet: $NS"
}

# Az API-kulcs a clusterből jön, és csak változóban él: soha nem írjuk ki.
load_api_key() {
  API_KEY="$(kubectl -n "$NS" get secret orszem-secrets -o jsonpath='{.data.BOOTSTRAP_API_KEY}' | base64 -d)"
}

# port_forward <service> <helyi port> <távoli port> [névtér]
port_forward() {
  local svc="$1" local_port="$2" remote_port="$3" ns="${4:-$NS}"
  local pf_log; pf_log="$(mktemp)"
  kubectl -n "$ns" port-forward "svc/$svc" "$local_port:$remote_port" >"$pf_log" 2>&1 &
  PF_PIDS+=("$!")
  # A készenlétet a kubectl kimenetéből olvassuk ki, nem próbakapcsolattal: egy azonnal
  # lezárt TCP-kapcsolat egyes szervereknél (pl. argocd-server) megszakítja a port-forwardot.
  for _ in $(seq 1 100); do
    if grep -q "Forwarding from" "$pf_log" 2>/dev/null; then rm -f "$pf_log"; return 0; fi
    sleep 0.1
  done
  echo "a port-forward nem indult el: $svc:$remote_port – $(cat "$pf_log")" >&2
  rm -f "$pf_log"
  return 1
}

cleanup_port_forwards() {
  for pid in "${PF_PIDS[@]:-}"; do [[ -n "$pid" ]] && kill "$pid" 2>/dev/null || true; done
}
trap cleanup_port_forwards EXIT

API="http://127.0.0.1:18000"
TARGET="http://127.0.0.1:18081"
SINK="http://127.0.0.1:18082"
PROM="http://127.0.0.1:19090"
# Ahogy az Őrszem a clusteren belül látja a demo-szolgáltatásokat.
IN_CLUSTER_TARGET="http://orszem-demo-target:8000/"
IN_CLUSTER_SINK="http://orszem-webhook-sink:8000/hooks"

forward_app() {
  port_forward orszem-api 18000 8000
  port_forward orszem-demo-target 18081 8000
  port_forward orszem-webhook-sink 18082 8000
}
forward_prometheus() { port_forward monitoring-kube-prometheus-prometheus 19090 9090 monitoring; }

api() { # api <METHOD> <path> [json]
  local method="$1" path="$2" body="${3:-}"
  if [[ -n "$body" ]]; then
    curl -fsS -X "$method" "$API$path" -H "X-API-Key: $API_KEY" -H 'Content-Type: application/json' -d "$body"
  else
    curl -fsS -X "$method" "$API$path" -H "X-API-Key: $API_KEY"
  fi
}

# Egy pillanatnyi PromQL-érték (üres, ha nincs adat).
promql() {
  curl -fsS --get "$PROM/api/v1/query" --data-urlencode "query=$1" \
    | python3 -c 'import json,sys; r=json.load(sys.stdin)["data"]["result"]; print(r[0]["value"][1] if r else "")'
}

# wait_until <mp> <leírás> <parancs...>: addig ismétli, amíg a parancs sikeres nem lesz.
wait_until() {
  local timeout="$1" what="$2"; shift 2
  local deadline=$(( $(date +%s) + timeout ))
  until "$@" >/dev/null 2>&1; do
    if (( $(date +%s) >= deadline )); then echo "időtúllépés: $what" >&2; return 1; fi
    sleep 1
  done
}

json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

create_monitor() { # create_monitor <név> [küszöb]
  api POST /monitors "{\"name\":\"$1\",\"url\":\"$IN_CLUSTER_TARGET\",\"interval_seconds\":1,\"timeout_seconds\":2,\"failure_threshold\":${2:-2},\"webhook_url\":\"$IN_CLUSTER_SINK\"}" | json 'd["id"]'
}
monitor_status_is() { [[ "$(api GET "/monitors/$1" | json 'd["status"]')" == "$2" ]]; }
