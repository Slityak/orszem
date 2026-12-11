#!/usr/bin/env bash
# Prod előléptetés kézzel (a release.yml automatikus PR-jának tartaléka).
# Külön ágon commitolja a values-prod.yaml tagváltását; a merge után az Argo CD telepít.
# Használat: scripts/promote.sh v1.0.0
set -euo pipefail

tag="${1:?használat: make promote TAG=v1.0.0}"
cd "$(dirname "$0")/.."

if [[ -n "$(git status --porcelain)" ]]; then
  echo "a munkakönyvtár nem tiszta; előbb commitolj vagy stash-elj" >&2
  exit 1
fi

branch="release/promote-${tag}"
git switch -c "$branch"
scripts/set-image-tag.sh prod "$tag"
git add deploy/helm/orszem/values-prod.yaml
git commit -m "chore(release): promote ${tag} to prod"

cat <<MSG

Kész: a(z) ${branch} ág tartalmazza a prod tagváltását.
Következő lépés (review után):
  git push -u origin ${branch}   # majd PR és merge a main-be
Az Argo CD a merge után szinkronizálja az orszem-prod környezetet.
MSG
