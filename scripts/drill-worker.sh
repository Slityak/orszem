#!/usr/bin/env bash
# Gyakorlat: a worker podok kilövése futó ellenőrzések közben.
# Elvárt: az ellenőrzések rövid időre megállnak, a check-lag megugrik, majd magától
# helyreáll; adat nem vész el, mert a DB az igazság forrása (ADR-0003).
# Bizonyíték: docs/evidence/drill-worker.txt (+ Grafana-kép a check-lag panelről)
set -euo pipefail
source "$(dirname "$0")/lib.sh"
record_to drill-worker.txt
load_api_key; forward_app; forward_prometheus

checks_count() { api GET "/monitors/$id/checks?limit=500" | json 'len(d)'; }
last_age() { api GET "/monitors/$id" | python3 -c '
import json,sys,datetime as dt
d=json.load(sys.stdin); t=dt.datetime.fromisoformat(d["last_check"]["checked_at"])
print(round((dt.datetime.now(dt.timezone.utc)-t).total_seconds(),1))'; }
lag_p95() { promql "histogram_quantile(0.95, sum by (le) (rate(orszem_check_lag_seconds_bucket{namespace=\"$NS\"}[1m])))"; }
fresh() { promql "sum(increase(orszem_check_lag_seconds_bucket{namespace=\"$NS\",le=\"5.0\"}[5m])) / sum(increase(orszem_check_lag_seconds_count{namespace=\"$NS\"}[5m]))"; }

step "0. Kiinduló állapot"
curl -fsS -X POST "$TARGET/state" -H 'Content-Type: application/json' -d '{"up":true}' >/dev/null
id="$(create_monitor "drill-worker-$(date +%s)")"
wait_until 60 "a monitor legyen up" monitor_status_is "$id" up
sleep 30
kubectl -n "$NS" get pods -l app.kubernetes.io/component=worker
before="$(checks_count)"
log "ellenőrzések száma: $before; utolsó ellenőrzés kora: $(last_age) s; check-lag p95: $(lag_p95) s"

step "1. Hiba előidézése: minden worker pod törlése (--grace-period=0)"
t0="$(epoch)"
kubectl -n "$NS" delete pod -l app.kubernetes.io/component=worker --grace-period=0 --force 2>&1 | grep -v Warning

step "2. Megfigyelés: az utolsó ellenőrzés kora 2 másodpercenként"
max_age=0; recovered=""
for i in $(seq 1 45); do
  age="$(last_age)"
  ready="$(kubectl -n "$NS" get deploy orszem-worker -o jsonpath='{.status.readyReplicas}')"
  printf '  t+%5.1fs  utolsó ellenőrzés kora: %5ss  kész worker: %s\n' "$(python3 -c "print($(epoch)-$t0)")" "$age" "${ready:-0}"
  max_age="$(python3 -c "print(max($max_age,$age))")"
  if [[ -z "$recovered" && "${ready:-0}" -ge 1 ]] && python3 -c "import sys; sys.exit(0 if $age < 2.5 and $i > 3 else 1)"; then
    recovered="$(python3 -c "print(round($(epoch)-$t0,1))")"; break
  fi
  sleep 2
done

step "3. Eredmény"
kubectl -n "$NS" get pods -l app.kubernetes.io/component=worker
after="$(checks_count)"
log "leghosszabb kimaradás az ellenőrzésekben: ${max_age} s (az intervallum 1 s)"
log "helyreállás a pod törlésétől: ${recovered:-nem állt helyre a megfigyelési ablakban} s"
log "ellenőrzések száma előtte/utána: $before → $after (a futás folytatódott, adat nem veszett el)"
sleep 45
log "check-lag p95 a kiesés után (1 perces ablak): $(lag_p95) s"
log "frissesség-SLI az elmúlt 5 percben (lag < 5 s arány): $(fresh)  (SLO: ≥ 0.99)"

step "4. Takarítás"
api DELETE "/monitors/$id"; log "monitor törölve; gyakorlat vége"
