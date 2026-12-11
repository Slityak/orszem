#!/usr/bin/env bash
# "Clean room" ellenőrzés: a repó friss clone-ja a REMOTE-ról egy ideiglenes könyvtárba,
# majd pontosan a README gyorsindítása: cp .env.example .env && make e2e.
# Azt bizonyítja, hogy a repó önmagában – a fejlesztői munkakönyvtár nélkül – működik.
# Kimenet: docs/evidence/clean-room.txt
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
remote="${1:-$(git -C "$ROOT" remote get-url origin)}"
out="$ROOT/docs/evidence/clean-room.txt"
work="$(mktemp -d)"
# Külön Compose-projektnév és portok, hogy ne ütközzön egy éppen futó fejlesztői stackkel.
export COMPOSE_PROJECT_NAME="orszem-cleanroom"
cleanup() { (cd "$work/orszem" 2>/dev/null && docker compose down -v --remove-orphans >/dev/null 2>&1) || true; rm -rf "$work"; }
trap cleanup EXIT

{
  echo "### clean-room futás: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "### remote: $remote"
  echo "### eszközök: $(docker --version); $(docker compose version); $(uv --version)"
  echo
  echo "\$ git clone $remote && cd orszem"
  git clone --quiet "$remote" "$work/orszem"
  cd "$work/orszem"
  echo "HEAD: $(git log -1 --format='%h %s')"
  echo
  echo "\$ cp .env.example .env"
  cp .env.example .env
  sed -i -e 's/^API_PORT=.*/API_PORT=28000/' -e 's/^TARGET_PORT=.*/TARGET_PORT=28081/' -e 's/^SINK_PORT=.*/SINK_PORT=28082/' .env
  echo "(a portok átírva 28000/28081/28082-re, hogy ne ütközzenek a futó környezettel)"
  echo
  echo "\$ make e2e"
  make e2e 2>&1 | grep -vE '^\s*#[0-9]+ |^ Container .* (Creating|Created|Starting|Waiting)|^#[0-9]+ '
  echo
  echo "### eredmény: SIKERES"
} 2>&1 | tee "$out"
