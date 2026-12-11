# Őrszem – a README minden parancsa ezekre a célokra hivatkozik.
SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

# Ha az eszközök a repó melletti .tools/bin-ben vannak (nem kötelező), azokat használjuk.
export PATH := $(CURDIR)/.tools/bin:$(PATH)

GH_OWNER ?= Slityak
GH_REPO  ?= orszem
TOFU     ?= tofu
TOFU_DIR := infra/tofu
export KUBECONFIG ?= $(CURDIR)/$(TOFU_DIR)/kubeconfig

# A .env betöltése a shellbe (a Compose magától olvassa; a teszteknek és a k6-nak kell).
LOAD_ENV := set -a; . ./.env; set +a

.PHONY: help
help: ## Ez a súgó
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

.env:
	@echo "Hiányzik a .env – futtasd: cp .env.example .env" >&2; exit 1

# ---------------------------------------------------------------- helyi környezet
.PHONY: up down logs
up: .env ## Compose stack indítása (build + healthcheckek megvárása)
	docker compose up -d --build --wait

down: ## Compose stack leállítása, az adatokkal együtt
	docker compose down -v --remove-orphans

logs: ## A szolgáltatások naplói (JSON)
	docker compose logs -f --tail=100

# ---------------------------------------------------------------- minőség
.PHONY: lint test e2e
lint: ## ruff (lint + formátum) és mypy --strict
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src

test: ## Unit- és integrációs tesztek (testcontainers: Docker kell hozzá), coverage-dzsel
	uv run pytest tests/unit tests/integration --cov --cov-report=term --cov-report=xml
	uv run coverage report --include='src/orszem/domain/*,src/orszem/jobs/*' --fail-under=80

e2e: up ## A 3 felhasználói folyamat a futó stack ellen
	$(LOAD_ENV); uv run pytest tests/e2e -v

# ---------------------------------------------------------------- Kubernetes
.PHONY: cluster secrets apps status destroy
cluster: ## kind cluster + Argo CD + monitoring + névterek + titkok (OpenTofu)
	$(TOFU) -chdir=$(TOFU_DIR) init -input=false
	# A helm/kubernetes provider a cluster adataiból konfigurálódik, ezért az első
	# futásnál előbb magát a clustert kell létrehozni (ADR-0008).
	$(TOFU) -chdir=$(TOFU_DIR) apply -input=false -auto-approve -target=kind_cluster.this
	$(TOFU) -chdir=$(TOFU_DIR) apply -input=false -auto-approve

secrets: ## Csak a titkok (újra)létrehozása a clusterben (a Gitbe semmi nem kerül)
	$(TOFU) -chdir=$(TOFU_DIR) apply -input=false -auto-approve \
	  -target=kubernetes_secret_v1.orszem

apps: ## Argo CD Application-ök (dev + prod)
	kubectl apply -f deploy/gitops/

status: ## Argo-alkalmazások és podok állapota
	kubectl -n argocd get applications.argoproj.io
	kubectl -n orszem-dev get pods
	kubectl -n orszem-prod get pods

destroy: ## A teljes kind cluster törlése
	$(TOFU) -chdir=$(TOFU_DIR) destroy -input=false -auto-approve

# ---------------------------------------------------------------- kiadás
.PHONY: promote set-owner
promote: ## Prod előléptetés kézzel: make promote TAG=v1.0.0
	scripts/promote.sh $(TAG)

set-owner: ## A GitHub owner/repo átírása mindenhol: make set-owner GH_OWNER=valaki
	scripts/set-owner.sh $(GH_OWNER) $(GH_REPO)

# ---------------------------------------------------------------- megbízhatóság
.PHONY: load load-k8s drill-rollback drill-argocd drill-restore drill-webhook drill-worker ansible-test evidence clean-room
load: ## k6 terheléses teszt (alapból a Compose API ellen)
	$(LOAD_ENV); scripts/load.sh

load-k8s: ## k6 a clusteren belülről: make load-k8s NS=orszem-prod
	TARGET_ENV=k8s NS=$(or $(NS),orszem-dev) scripts/load.sh

drill-argocd: ## Gyakorlat: vészhelyzeti rollback az Argo CD history-ból: make drill-argocd ID=2
	scripts/drill-argocd-rollback.sh $(ID)

ansible-test: ## Az Ansible playbook kétszeri futtatása tiszta Ubuntu konténerben (idempotencia)
	scripts/ansible-test.sh

drill-rollback: ## Gyakorlat: hibás release a devben, majd GitOps-rollback
	scripts/drill-rollback.sh

drill-restore: ## Gyakorlat: adatvesztés és visszaállítás pg_dump mentésből (RTO/RPO)
	scripts/drill-restore.sh

drill-webhook: ## Gyakorlat: webhook-fogadó kiesése, dead letter, újraküldés
	scripts/drill-webhook.sh

drill-worker: ## Gyakorlat: worker pod kilövése ellenőrzések közben
	scripts/drill-worker.sh

evidence: ## Állapot-bizonyítékok gyűjtése a docs/evidence/ mappába
	scripts/collect-evidence.sh

clean-room: ## Friss clone a remote-ról, és azon `make e2e`
	scripts/clean-room.sh

# (PR-CI ellenőrzés)
