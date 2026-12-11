#!/usr/bin/env bash
# Gyakorlat: adatvesztés (a monitors tábla eldobása) és visszaállítás pg_dump mentésből.
# Méri az RTO-t (az adatvesztéstől a helyes API-válaszig) és megmutatja az RPO-t
# (a mentés után létrehozott adat elvész).
# Runbook: docs/runbooks/db-restore.md   Bizonyíték: docs/evidence/drill-restore.txt
set -euo pipefail
source "$(dirname "$0")/lib.sh"
record_to drill-restore.txt
load_api_key; forward_app

psql() { kubectl -n "$NS" exec orszem-postgres-0 -- psql -U orszem -d orszem -At -c "$1"; }
count_api() { api GET /monitors | json 'len(d)'; }
names() { api GET /monitors | json 'sorted(x["name"] for x in d if x["name"].startswith("restore-"))'; }

step "0. Kiinduló adatok: 3 monitor, amit a mentés tartalmazni fog"
stamp="$(date +%s)"
for i in 1 2 3; do create_monitor "restore-$stamp-in-backup-$i" >/dev/null; done
log "monitorok az API szerint: $(count_api); a DB-ben: $(psql 'select count(*) from monitors')"

step "1. Mentés (a CronJobból indított Job – ugyanaz a kód, mint az ütemezett mentés)"
job="backup-drill-$stamp"
kubectl -n "$NS" create job "$job" --from=cronjob/orszem-backup
kubectl -n "$NS" wait --for=condition=complete "job/$job" --timeout=180s
t_backup="$(epoch)"
kubectl -n "$NS" logs "job/$job" | tail -n 4
dump="$(kubectl -n "$NS" logs "job/$job" | sed -n 's|^backup ok: /backup/\(.*\.dump\) .*|\1|p')"
log "mentés: $dump"

step "2. A mentés UTÁN keletkező adat (ez fog elveszni: RPO)"
sleep 5
create_monitor "restore-$stamp-after-backup" >/dev/null
before="$(count_api)"
log "monitorok az adatvesztés előtt: $before"; names

step "3. Adatvesztés: DROP TABLE monitors CASCADE"
t_loss="$(epoch)"
psql 'DROP TABLE monitors CASCADE'
log "RPO ennél az esetnél (az utolsó mentés óta eltelt idő): $(python3 -c "print(round($t_loss-$t_backup,1))") s"
log "API-válasz adatvesztés után: HTTP $(curl -s -o /dev/null -w '%{http_code}' "$API/monitors" -H "X-API-Key: $API_KEY") (elvárt: 500)"
log "readyz: HTTP $(curl -s -o /dev/null -w '%{http_code}' "$API/readyz") (a DB él, csak a tábla hiányzik – ezt a readiness nem látja)"

step "4. Visszaállítás a runbook szerint (pg_restore Job a mentés-PVC-ről)"
kubectl -n "$NS" delete job orszem-restore --ignore-not-found >/dev/null
sed "s|__DUMP__|$dump|g" "$ROOT/scripts/restore-job.yaml" | kubectl -n "$NS" apply -f -
kubectl -n "$NS" wait --for=condition=complete job/orszem-restore --timeout=180s
kubectl -n "$NS" logs job/orszem-restore | tail -n 2

step "5. Ellenőrzés az API-n keresztül"
wait_until 60 "az API újra válaszoljon" api GET /monitors
t_ok="$(epoch)"
after="$(count_api)"
log "monitorok visszaállítás után: $after (adatvesztés előtt: $before)"; names
log "RTO (adatvesztéstől a helyes API-válaszig): $(python3 -c "print(round($t_ok-$t_loss,1))") s"
log "elveszett sorok: $((before - after)) (a mentés után létrehozott monitor – elvárt: 1)"
log "idegen kulcsok a monitors táblára visszaállítás után: $(psql "select count(*) from pg_constraint where confrelid='monitors'::regclass")  (elvárt: 2)"
sleep 5
log "az ellenőrzések újra futnak: utolsó check_results sor kora $(psql "select round(extract(epoch from now()-max(checked_at))::numeric,1) from check_results") s"

step "6. Takarítás"
for mid in $(api GET /monitors | json '" ".join(x["id"] for x in d if x["name"].startswith("restore-"))'); do api DELETE "/monitors/$mid"; done
kubectl -n "$NS" delete job "$job" orszem-restore --ignore-not-found >/dev/null
log "gyakorlat vége"
