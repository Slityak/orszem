#!/usr/bin/env bash
# Gyakorlat: hibás release a dev környezetben, majd GitOps-rollback (`git revert`).
#
# A hibás release egy valódi Git-commit: a values-dev.yaml-ben az API readiness probe-ja
# nem létező útvonalra mutat, ezért az új podok soha nem lesznek készek. Elvárt:
#   - a rollout megáll, de a régi podok végig kiszolgálnak (maxUnavailable: 0),
#   - a `git revert` + Argo-szinkron után a rendszer újra Synced/Healthy.
# FIGYELEM: a szkript két commitot pushol a main ágra (a hibás release-t és a revertet).
# Runbook: docs/runbooks/rollback.md   Bizonyíték: docs/evidence/drill-rollback.txt
set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$ROOT"
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || { echo "a munkakönyvtár nem tiszta" >&2; exit 1; }
record_to drill-rollback.txt
load_api_key; port_forward orszem-api 18000 8000

app_state() { kubectl -n argocd get applications.argoproj.io orszem-dev -o jsonpath='{.status.sync.status}/{.status.health.status} rev={.status.sync.revision}'; }
synced_to() { [[ "$(kubectl -n argocd get applications.argoproj.io orszem-dev -o jsonpath='{.status.sync.revision}')" == "$1" ]]; }
healthy() { [[ "$(kubectl -n argocd get applications.argoproj.io orszem-dev -o jsonpath='{.status.sync.status}/{.status.health.status}')" == "Synced/Healthy" ]]; }
refresh() { kubectl -n argocd annotate applications.argoproj.io orszem-dev argocd.argoproj.io/refresh=normal --overwrite >/dev/null; }

# Folyamatos kérések a háttérben: ebből látszik, hogy közben volt-e kiesés.
probe_log="$(mktemp)"
( while true; do
    printf '%s %s\n' "$(date +%s)" "$(curl -s -o /dev/null -m 2 -w '%{http_code}' "$API/monitors" -H "X-API-Key: $API_KEY")" >> "$probe_log"
    sleep 0.5
  done ) &
probe_pid=$!
trap 'kill $probe_pid 2>/dev/null || true; cleanup_port_forwards; rm -f "$probe_log"' EXIT

step "0. Kiinduló állapot"
log "Argo: $(app_state)"
kubectl -n "$NS" get deploy orszem-api
kubectl -n "$NS" get rs -l app.kubernetes.io/component=api

step "1. Hibás release: a readiness probe nem létező útvonalra mutat (Git-commit + push)"
printf '\napi:\n  readinessPath: /does-not-exist   # DRILL: szándékosan hibás release\n' >> deploy/helm/orszem/values-dev.yaml
git commit -qam "drill(dev): release with a broken readiness probe [skip ci]"
bad="$(git rev-parse HEAD)"
git push -q origin HEAD:main
t_bad="$(epoch)"
log "hibás commit: ${bad:0:7}"
refresh
wait_until 180 "az Argo vegye fel a hibás commitot" synced_to "$bad"
log "Argo szinkronizálta: $(app_state)"

step "2. Megfigyelés: a rollout elakad, a régi pod kiszolgál"
sleep 45
kubectl -n "$NS" rollout status deploy/orszem-api --timeout=20s || log "→ a rollout NEM készült el (ez az elvárt viselkedés)"
kubectl -n "$NS" get pods -l app.kubernetes.io/component=api
kubectl -n "$NS" get rs -l app.kubernetes.io/component=api
log "Argo: $(app_state)"
log "az API közben: HTTP $(curl -s -o /dev/null -w '%{http_code}' "$API/monitors" -H "X-API-Key: $API_KEY")"

step "3. Rollback GitOps-úton: git revert + push"
t_revert="$(epoch)"
git revert --no-edit "$bad" >/dev/null
good="$(git rev-parse HEAD)"
git push -q origin HEAD:main
log "revert commit: ${good:0:7}"
refresh
wait_until 180 "az Argo vegye fel a revertet" synced_to "$good"
wait_until 180 "Synced/Healthy" healthy
t_ok="$(epoch)"
kubectl -n "$NS" rollout status deploy/orszem-api --timeout=120s
kubectl -n "$NS" get pods -l app.kubernetes.io/component=api
log "Argo: $(app_state)"

step "4. Eredmény"
kill $probe_pid 2>/dev/null || true
total="$(wc -l < "$probe_log")"; ok="$(grep -c ' 200$' "$probe_log" || true)"
log "a hibás release élettartama (push → helyreállt): $(python3 -c "print(round($t_ok-$t_bad,1))") s"
log "helyreállítási idő (revert → Synced/Healthy): $(python3 -c "print(round($t_ok-$t_revert,1))") s"
log "kérések a gyakorlat alatt: $total, ebből HTTP 200: $ok → sikertelen: $((total-ok))"
step "Argo CD history"
kubectl -n argocd get applications.argoproj.io orszem-dev -o jsonpath='{range .status.history[*]}{.id}{"\t"}{.deployedAt}{"\t"}{.revision}{"\n"}{end}' | tail -n 6
step "Git-előzmény"
git log --oneline -n 3
