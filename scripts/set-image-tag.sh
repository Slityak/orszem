#!/usr/bin/env bash
# Egy környezet image-tagjének átírása a values-fájlban (a GitOps "deploy" művelete).
# Használat: scripts/set-image-tag.sh <dev|prod> <tag>
set -euo pipefail

env_name="${1:?környezet kell: dev vagy prod}"
tag="${2:?tag kell, pl. sha-1a2b3c4 vagy v1.0.0}"
file="$(dirname "$0")/../deploy/helm/orszem/values-${env_name}.yaml"

[[ -f "$file" ]] || { echo "nincs ilyen values-fájl: $file" >&2; exit 1; }
[[ "$tag" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "érvénytelen tag: $tag" >&2; exit 1; }

# Csak a legfelső szintű `image:` blokk `tag:` sorát írjuk át.
sed -i -E "/^image:/,/^[^[:space:]#]/ s|^(  tag:[[:space:]]*).*|\1${tag}|" "$file"
grep -qE "^  tag:[[:space:]]*${tag}\$" "$file" || { echo "a tag átírása nem sikerült" >&2; exit 1; }
echo "values-${env_name}.yaml: image.tag = ${tag}"
