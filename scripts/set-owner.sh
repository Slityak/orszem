#!/usr/bin/env bash
# A GitHub owner/repo átírása minden helyen, ahol konkrétan szerepelnie kell
# (Argo CD repoURL, image-név, README-hivatkozások).
# Használat: scripts/set-owner.sh <owner> [repo]
set -euo pipefail

owner="${1:?owner kell}"
repo="${2:-orszem}"
cd "$(dirname "$0")/.."

current_url="$(grep -m1 -oE 'https://github.com/[^/]+/[^/. ]+' deploy/gitops/orszem-dev.yaml)"
old_owner="$(cut -d/ -f4 <<<"$current_url")"
old_repo="$(cut -d/ -f5 <<<"$current_url")"
lower() { tr '[:upper:]' '[:lower:]' <<<"$1"; }

# A GHCR csak kisbetűs nevet fogad el, a GitHub URL-ben megmarad az eredeti írásmód.
git ls-files -z -- deploy/gitops deploy/helm README.md docs Dockerfile Makefile scripts .github \
  | xargs -0 sed -i \
      -e "s|github.com/${old_owner}/${old_repo}|github.com/${owner}/${repo}|g" \
      -e "s|ghcr.io/$(lower "$old_owner")/$(lower "$old_repo")|ghcr.io/$(lower "$owner")/$(lower "$repo")|g" \
      -e "s|^GH_OWNER ?= .*|GH_OWNER ?= ${owner}|" \
      -e "s|^GH_REPO  ?= .*|GH_REPO  ?= ${repo}|"
echo "átírva: ${old_owner}/${old_repo} -> ${owner}/${repo}"
git status --short
