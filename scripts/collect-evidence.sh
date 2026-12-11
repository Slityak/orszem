#!/usr/bin/env bash
# Pillanatfelvétel a futó cluster állapotáról a docs/evidence/ mappába.
# Titkot nem ír ki: Secretekből csak a kulcsok neve és az értékek hossza szerepel.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
record_to cluster-state.txt

step "Node-ok és verziók"
kubectl get nodes -o wide | cut -c1-120
kubectl version 2>/dev/null | head -n 3

step "Argo CD alkalmazások"
kubectl -n argocd get applications.argoproj.io \
  -o custom-columns='NAME:.metadata.name,SYNC:.status.sync.status,HEALTH:.status.health.status,REVISION:.status.sync.revision'
echo; echo "a ténylegesen futó image (az api Deployment podsablonjából):"
for ns in orszem-dev orszem-prod; do
  printf '  %-12s %s\n' "$ns" "$(kubectl -n "$ns" get deploy orszem-api -o jsonpath='{.spec.template.spec.containers[?(@.name=="api")].image}')"
done
for app in orszem-dev orszem-prod; do
  echo; echo "history – $app (id, időpont, Git-revízió):"
  kubectl -n argocd get applications.argoproj.io "$app" \
    -o jsonpath='{range .status.history[*]}{.id}{"\t"}{.deployedAt}{"\t"}{.revision}{"\n"}{end}' | tail -n 8
done

for ns in orszem-dev orszem-prod; do
  step "$ns: workloadok"
  kubectl -n "$ns" get deploy,statefulset,cronjob -o wide | cut -c1-150
  kubectl -n "$ns" get pods
  kubectl -n "$ns" get pvc
  echo; echo "titkok (csak kulcsnév és hossz):"
  kubectl -n "$ns" get secret orszem-secrets -o json \
    | python3 -c 'import json,sys,base64; [print("  %s: %d karakter" % (k, len(base64.b64decode(v)))) for k,v in json.load(sys.stdin)["data"].items()]'
done

step "Monitoring: ServiceMonitor, PrometheusRule, dashboard"
kubectl get servicemonitors.monitoring.coreos.com,prometheusrules.monitoring.coreos.com -A | grep -E 'NAMESPACE|orszem'
kubectl -n orszem-dev get configmap -l grafana_dashboard=1

forward_prometheus
step "Prometheus: scrape-célok (up)"
curl -fsS --get "$PROM/api/v1/query" --data-urlencode 'query=up{namespace=~"orszem-.*"}' \
  | python3 -c 'import json,sys; [print("  %-12s %-18s up=%s" % (r["metric"]["namespace"], r["metric"]["service"], r["value"][1])) for r in sorted(json.load(sys.stdin)["data"]["result"], key=lambda r: (r["metric"]["namespace"], r["metric"]["service"]))]'

step "Prometheus: SLI recording rule-ok pillanatnyi értéke"
for rule in orszem:http_error_ratio:rate1h orszem:http_latency_good_ratio:rate1h orszem:check_fresh_ratio:rate1h; do
  curl -fsS --get "$PROM/api/v1/query" --data-urlencode "query=$rule" \
    | python3 -c 'import json,sys; rule=sys.argv[1]; [print("  %-42s %-12s %s" % (rule, r["metric"]["namespace"], r["value"][1])) for r in json.load(sys.stdin)["data"]["result"]]' "$rule"
done

step "Prometheus: riasztási szabályok állapota"
curl -fsS "$PROM/api/v1/rules?type=alert" \
  | python3 -c 'import json,sys; [print("  %-34s %s" % (r["name"], r["state"])) for g in json.load(sys.stdin)["data"]["groups"] if g["name"]=="orszem.alerts" for r in g["rules"]]' | sort -u

step "Egy API-napló minta (JSON, request_id-val)"
# Egy hitelesítés nélküli kérés (401), hogy frissen indult podnál is legyen kérésnapló.
kubectl -n orszem-dev exec deploy/orszem-api -c api -- python -c \
  'import urllib.request, urllib.error
try: urllib.request.urlopen("http://127.0.0.1:8000/monitors")
except urllib.error.HTTPError as e: print("válasz:", e.code)'
kubectl -n orszem-dev logs deploy/orszem-api -c api --tail=200 | grep '"http_request"' | tail -n 2
step "Egy worker-napló minta (job_id, monitor_id)"
# Ideiglenes monitor, hogy a workernek biztosan legyen friss ellenőrzése a naplóban.
load_api_key; forward_app
evidence_monitor="$(create_monitor "evidence-$(date +%s)")"
sleep 5
api DELETE "/monitors/$evidence_monitor"
kubectl -n orszem-dev logs deploy/orszem-worker -c worker --tail=200 | grep '"check_completed"' | tail -n 2 || true
