#!/usr/bin/env bash
# Az Ansible playbook kipróbálása egy TISZTA Ubuntu 24.04 konténerben, kétszer egymás után.
# A második futásnak changed=0-t kell adnia (idempotencia). A kimenet bizonyítékként a
# docs/evidence/ansible-idempotency.txt fájlba kerül.
#
# Korlát: a konténerben nincs systemd, ezért a Docker szolgáltatás elindítása
# (docker_manage_service) itt ki van kapcsolva; minden más lépés ténylegesen lefut.
set -euo pipefail
cd "$(dirname "$0")/.."
out="docs/evidence/ansible-idempotency.txt"
image="${ANSIBLE_TEST_IMAGE:-ubuntu:24.04}"

docker run --rm -v "$PWD/infra/ansible:/ansible:ro" -e ANSIBLE_FORCE_COLOR=0 "$image" bash -ec '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq >/dev/null
  apt-get install -y -qq ansible-core sudo >/dev/null 2>&1
  cd /ansible
  echo "### környezet: $(. /etc/os-release; echo "$PRETTY_NAME"), $(ansible --version | head -1)"
  for run in 1 2; do
    echo
    echo "### ${run}. futás: ansible-playbook site.yml -e docker_manage_service=false"
    ansible-playbook site.yml -e docker_manage_service=false -e docker_user=root
  done
  echo
  echo "### telepített verziók"
  docker --version; docker compose version; kind version; kubectl version --client | head -1
  helm version --short; tofu version | head -1; k6 version; uv --version
' | tee "$out"

# A bizonyíték csak akkor ér valamit, ha a feltétel tényleg teljesül.
second_run="$(awk "/### 2. futás/{flag=1} flag" "$out" | grep -E "^localhost .*changed=")"
echo
echo "2. futás összegzése: $second_run"
grep -q "changed=0 " <<<"$second_run" && grep -q "failed=0 " <<<"$second_run" \
  || { echo "NEM idempotens!" >&2; exit 1; }
echo "OK: a második futás changed=0, failed=0"
