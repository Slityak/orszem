#!/usr/bin/env bash
# Gyakorlat: vészhelyzeti rollback az Argo CD history-ból (docs/runbooks/rollback.md, 3. pont).
# Megmutatja, hogy auto-sync mellett a rollback nem megy, és hogy az auto-sync
# visszakapcsolása után az Argo visszaírja a Git szerinti állapotot.
# Kell hozzá az `argocd` CLI. Használat: scripts/drill-argocd-rollback.sh <history id>
set -euo pipefail
source "$(dirname "$0")/lib.sh"
target_id="${1:?add meg, melyik history id-re lépjen vissza (argocd app history orszem-dev)}"
record_to argocd-emergency-rollback.txt

# Az argocd CLI saját port-forward módját használjuk: a külső `kubectl port-forward`-ot a
# CLI gRPC-kapcsolata megszakítja ("lost connection to pod").
export ARGOCD_OPTS="--port-forward --port-forward-namespace argocd --plaintext"
# A jelszó csak a parancs argumentumában él, nem írjuk ki.
argocd login --username admin \
  --password "$(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d)" >/dev/null

image() { kubectl -n "$NS" get deploy orszem-api -o jsonpath='{.spec.template.spec.containers[0].image}'; }
state() { kubectl -n argocd get applications.argoproj.io orszem-dev -o jsonpath='{.status.sync.status}/{.status.health.status}'; }
healthy() { [[ "$(state)" == "Synced/Healthy" ]]; }
git_tag="$(sed -n '/^image:/,/^[^[:space:]#]/ s/^  tag:[[:space:]]*//p' "$ROOT/deploy/helm/orszem/values-dev.yaml" | head -n1)"

step "0. Kiinduló állapot"
argocd app history orszem-dev | tail -n 8
log "futó image: $(image)   állapot: $(state)   Git szerinti tag: $git_tag"

step "1. Rollback auto-sync MELLETT (elvárt: az Argo CD elutasítja)"
echo "\$ argocd app rollback orszem-dev $target_id"
argocd app rollback orszem-dev "$target_id" 2>&1 | tail -n 1 || true

step "2. Auto-sync kikapcsolása, utána rollback"
echo "\$ argocd app set orszem-dev --sync-policy none"
argocd app set orszem-dev --sync-policy none
echo "\$ argocd app rollback orszem-dev $target_id"
argocd app rollback orszem-dev "$target_id" >/dev/null
kubectl -n "$NS" rollout status deploy/orszem-api --timeout=180s | tail -n 1
log "futó image: $(image)   állapot: $(state)   (eltér a Gittől: $git_tag)"

step "3. Auto-sync visszakapcsolása: az Argo visszaírja a Git szerinti állapotot"
echo "\$ argocd app set orszem-dev --sync-policy automated --auto-prune --self-heal"
argocd app set orszem-dev --sync-policy automated --auto-prune --self-heal
sleep 5
wait_until 300 "vissza a Git szerinti állapotra" healthy
kubectl -n "$NS" rollout status deploy/orszem-api --timeout=180s | tail -n 1
log "futó image: $(image)   állapot: $(state)"

step "Tanulság"
echo "GitOps alatt a history-rollback csak ideiglenes vészmegoldás: a tartós javítás a git revert."
argocd logout port-forward >/dev/null 2>&1 || true
