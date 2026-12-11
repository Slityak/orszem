#!/usr/bin/env bash
# Gyakorlat: a webhook-fogadó kiesése → újrapróbálások → dead letter → kézi újraküldés.
# Runbook: docs/runbooks/webhook-dlq.md   Bizonyíték: docs/evidence/drill-webhook.txt
set -euo pipefail
source "$(dirname "$0")/lib.sh"
record_to drill-webhook.txt
load_api_key; forward_app; forward_prometheus

metric() { promql "sum(orszem_webhook_deliveries_total{namespace=\"$NS\",status=\"$1\"})"; }
deliveries() { api GET "/deliveries?status=$1" | json "[x for x in d if x['payload']['monitor']['id']=='$id']"; }
has_delivery() { [[ "$(api GET "/deliveries?status=$1" | json "len([x for x in d if x['payload']['monitor']['id']=='$id'])")" -ge 1 ]]; }

step "0. Kiinduló állapot"
curl -fsS -X POST "$TARGET/state" -H 'Content-Type: application/json' -d '{"up":true}' >/dev/null
curl -fsS -X POST "$SINK/mode" -H 'Content-Type: application/json' -d '{"fail":false}' >/dev/null
id="$(create_monitor "drill-webhook-$(date +%s)")"
log "monitor: $id"
wait_until 60 "a monitor legyen up" monitor_status_is "$id" up
log "a monitor állapota: up"
log "metrika előtte: succeeded=$(metric succeeded) retry=$(metric retry) failed=$(metric failed)"

step "1. Hiba előidézése: a fogadó minden kérésre 500-at ad, a figyelt cél leáll"
curl -fsS -X POST "$SINK/mode" -H 'Content-Type: application/json' -d '{"fail":true}'; echo
curl -fsS -X POST "$TARGET/state" -H 'Content-Type: application/json' -d '{"up":false}'; echo
t_fail="$(epoch)"
wait_until 60 "a monitor legyen down" monitor_status_is "$id" down
log "incidens megnyílt; a kézbesítés újrapróbálkozik (exponenciális visszalépés)"

step "2. Észlelés: a kézbesítés failed (dead letter) állapotba kerül"
wait_until 120 "failed kézbesítés" has_delivery failed
t_dead="$(epoch)"
deliveries failed | python3 -c 'import ast,sys,json; print(json.dumps([{k:x[k] for k in ("id","event","status","attempts","last_error")} for x in ast.literal_eval(sys.stdin.read())], indent=2))'
delivery_id="$(api GET '/deliveries?status=failed' | json "[x['id'] for x in d if x['payload']['monitor']['id']=='$id'][0]")"
log "a fogadóhoz megérkezett események száma erre a monitorra: $(curl -fsS "$SINK/hooks" | json "len([h for h in d if h['body']['monitor']['id']=='$id'])") (elvárt: 0)"
log "dead letterig eltelt idő: $(python3 -c "print(round($t_dead-$t_fail,1))") s"

step "3. Helyreállítás: a fogadó megjavul, a kézbesítést kézzel újraküldjük"
curl -fsS -X POST "$SINK/mode" -H 'Content-Type: application/json' -d '{"fail":false}'; echo
t_retry="$(epoch)"
api POST "/deliveries/$delivery_id/retry" | json '{k:d[k] for k in ("id","status","attempts")}'
wait_until 60 "succeeded kézbesítés" has_delivery succeeded
t_ok="$(epoch)"
log "újraküldés → succeeded: $(python3 -c "print(round($t_ok-$t_retry,1))") s"
log "a fogadóhoz megérkezett: $(curl -fsS "$SINK/hooks" | json "[h['event'] for h in d if h['body']['monitor']['id']=='$id']")"
log "ismételt retry (elvárt: 409): HTTP $(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/deliveries/$delivery_id/retry" -H "X-API-Key: $API_KEY")"

step "4. Metrikák utána (15 s scrape-intervallum után)"
sleep 20
log "metrika utána: succeeded=$(metric succeeded) retry=$(metric retry) failed=$(metric failed)"

step "5. Takarítás"
curl -fsS -X POST "$TARGET/state" -H 'Content-Type: application/json' -d '{"up":true}' >/dev/null
api DELETE "/monitors/$id"; log "monitor törölve; gyakorlat vége"
