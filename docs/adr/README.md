# Architekturális döntések (ADR)

Minden technológiai döntés a rendszer igényeiből indul ki; az elvetett alternatívák és az
okuk is szerepel. Formátum: kontextus → döntés → következmények → elvetett alternatívák.

| # | Döntés |
|---|---|
| [0001](0001-python-fastapi-sqlalchemy-uv.md) | Python 3.12, FastAPI, szinkron SQLAlchemy 2, Alembic, uv |
| [0002](0002-egy-image-tobb-belepesi-pont.md) | Egy image, több belépési pont |
| [0003](0003-redis-rq-db-vezerelt-utemezes.md) | Redis + RQ, DB-vezérelt ütemezéssel és újrapróbálással |
| [0004](0004-kind-helm-dev-prod.md) | kind, saját Helm chart, dev és prod névtér |
| [0005](0005-ssrf-allowlist.md) | SSRF-védelem allowlisttel |
| [0006](0006-argo-cd-gitops.md) | Argo CD (GitOps) |
| [0007](0007-titkok-opentofu.md) | A titkokat az OpenTofu generálja, a Gitben nincs titok |
| [0008](0008-retegek-ansible-tofu-argocd.md) | Rétegek: Ansible → OpenTofu → Argo CD |
| [0009](0009-megfigyelhetoseg.md) | kube-prometheus-stack és structlog JSON-naplók |
| [0010](0010-postgres-statefulset-pg-dump.md) | PostgreSQL saját StatefulSettel és `pg_dump` mentéssel |
