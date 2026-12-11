# Architektúra

Az Őrszem egy uptime-monitor és riasztó szolgáltatás. A felhasználó API-n keresztül
figyelendő URL-eket (monitorokat) vesz fel; a rendszer ezeket időközönként HTTP-vel
ellenőrzi, az eredményt eltárolja, tartós hiba esetén incidenst nyit és webhookon riaszt,
helyreálláskor pedig lezárja az incidenst. A sikertelen webhookokat újrapróbálja, a végleg
sikerteleneket megőrzi, és kérésre újraküldi.

Ez szándékosan több, mint egy CRUD-alkalmazás: van benne ütemezett háttérfeldolgozás,
állapotgép, kimenő integráció (webhook) újrapróbálással és dead letter kezeléssel.

## Komponensek

```mermaid
flowchart LR
    user([Felhasználó / kliens])
    subgraph orszem [Őrszem – egy image, több belépési pont]
        api[api<br/>FastAPI REST]
        scheduler[scheduler<br/>esedékes munka kiválasztása]
        worker[worker<br/>RQ: ellenőrzés + webhook]
    end
    pg[(PostgreSQL<br/>az igazság forrása)]
    redis[(Redis<br/>feladatsor)]
    target[[figyelt célok<br/>pl. demo-target]]
    hook[[webhook-fogadó<br/>pl. webhook-sink]]
    prom[(Prometheus + Grafana)]

    user -- "X-API-Key" --> api
    api --> pg
    scheduler -- "FOR UPDATE SKIP LOCKED + lease" --> pg
    scheduler -- enqueue --> redis
    redis --> worker
    worker -- "HTTP GET" --> target
    worker -- "eredmény, incidens, kézbesítés" --> pg
    worker -- "HTTP POST" --> hook
    prom -. "/metrics" .-> api
    prom -. "/metrics" .-> scheduler
    prom -. "/metrics" .-> worker
```

| Komponens | Belépési pont | Feladat |
|---|---|---|
| `api` | `uvicorn orszem.api.main:app` | REST API, Swagger UI (`/docs`), `/healthz`, `/readyz`, `/metrics` |
| `scheduler` | `python -m orszem.scheduler` | A lejárt monitorokat és webhook-kézbesítéseket kiválasztja a DB-ből, és sorba teszi |
| `worker` | `python -m orszem.worker` | HTTP-ellenőrzés, incidens-állapotgép, webhook-kézbesítés |
| `demo-target` | `uvicorn orszem.demo.target:app` | Kapcsolható állapotú tesztcél (`POST /state`) |
| `webhook-sink` | `uvicorn orszem.demo.sink:app` | Webhook-fogadó, hibázó módba kapcsolható (`POST /mode`) |
| PostgreSQL 16 | hivatalos image | Tartós adattárolás |
| Redis 7 | hivatalos image | Feladatsor (RQ), perzisztencia nélkül |

Mind az öt saját komponens **ugyanabból az image-ből** fut, más paranccsal
([ADR-0002](adr/0002-egy-image-tobb-belepesi-pont.md)).

## A kód rétegei

```
src/orszem/
├── domain/   tiszta üzleti logika, I/O nélkül: incidens-állapotgép, backoff, allowlist, payload
├── jobs/     vékony adapterek: HTTP-hívás + a domain döntésének rögzítése a DB-ben
├── api/      vékony adapterek: validálás, azonosítás, lekérdezések
├── core/     konfiguráció, DB-session, modellek, naplózás, metrikák, ops-szerver
├── scheduler.py, worker.py, cli.py   folyamat-belépési pontok
└── demo/     a két demo-szolgáltatás
```

A `domain/` nem importál sem adatbázist, sem hálózatot, ezért unit tesztekkel teljesen
lefedhető; a `jobs/` és az `api/` valódi PostgreSQL és Redis ellen, integrációs tesztekkel.

## Ütemezés és hibatűrés

**A DB az igazság forrása, a Redis csak szállítóközeg**
([ADR-0003](adr/0003-redis-rq-db-vezerelt-utemezes.md)).

1. A scheduler minden körben (`SCHEDULER_TICK_SECONDS`) kiválasztja azokat a monitorokat,
   ahol `enabled AND next_check_at <= now()`, `SELECT … FOR UPDATE SKIP LOCKED`
   lekérdezéssel, és **ugyanabban a tranzakcióban** előre tolja a `next_check_at` értékét
   egy intervallummal. Ez a „lease”.
2. A commit után RQ-feladatként sorba teszi az ellenőrzéseket.
3. A worker elvégzi a HTTP-hívást (DB-kapcsolat tartása nélkül), majd egy rövid
   tranzakcióban rögzíti az eredményt és lépteti az állapotgépet.

Következmények:

- **Ha a sorba tett feladat elvész** (a Redis újraindul, a worker összeomlik), a monitor a
  lease lejártakor újra esedékes: legfeljebb egy intervallumnyi késés keletkezik,
  adatvesztés nem. Ezt méri a frissesség-SLI ([slo.md](slo.md)), és ezt mutatja meg a
  worker-kiesés gyakorlat ([evidence](evidence/README.md)).
- **Több scheduler-replika sem ütemez duplán**, mert a `SKIP LOCKED` átugorja a másik
  által zárolt sorokat. Teszt: `tests/integration/test_scheduler.py`.
- **Az incidensnyitás idempotens:** az `incidents(monitor_id) WHERE resolved_at IS NULL`
  részleges unique index garantálja, hogy monitoronként legfeljebb egy nyitott incidens
  legyen; a nyitás `INSERT … ON CONFLICT DO NOTHING`. Teszt:
  `tests/integration/test_incident_pipeline.py`.
- **A webhook-újrapróbálás is DB-vezérelt** (outbox-minta): a kézbesítés egy sor a
  `webhook_deliveries` táblában, `next_attempt_at` értékkel. Sikertelen kísérlet után
  `base * 2^attempts` múlva lesz újra esedékes; `WEBHOOK_MAX_ATTEMPTS` kísérlet után
  `failed` (dead letter). A kézbesítés **legalább egyszeri** (at-least-once): ha a worker a
  sikeres POST és a DB-írás között hal meg, a fogadó kétszer kaphatja meg ugyanazt az
  eseményt – ezért van a payloadban `incident_id` és `event`, amivel a fogadó
  deduplikálhat.
- **SSRF-védelem:** a figyelhető célokat és a webhook-címeket allowlist korlátozza
  ([ADR-0005](adr/0005-ssrf-allowlist.md)).

## Adatmodell

```mermaid
erDiagram
    api_keys ||--o{ monitors : birtokol
    monitors ||--o{ check_results : "ellenőrzések"
    monitors ||--o{ incidents : "incidensek"
    incidents ||--o{ webhook_deliveries : "értesítések"

    api_keys { uuid id PK
               text name
               text key_hash UK "SHA-256, a nyers kulcs nincs tárolva" }
    monitors { uuid id PK
               uuid owner_key_id FK
               text url
               int interval_seconds
               int failure_threshold
               text webhook_url
               text status "unknown | up | down"
               int consecutive_failures
               timestamptz next_check_at "a lease" }
    check_results { bigint id PK
                    uuid monitor_id FK
                    timestamptz scheduled_at
                    timestamptz checked_at
                    bool ok
                    int status_code
                    int latency_ms }
    incidents { uuid id PK
                uuid monitor_id FK
                timestamptz opened_at
                timestamptz resolved_at "NULL = nyitott (részleges unique index)"
                text cause }
    webhook_deliveries { uuid id PK
                         uuid incident_id FK
                         text event "incident.opened | incident.resolved"
                         jsonb payload
                         text status "pending | succeeded | failed"
                         int attempts
                         timestamptz next_attempt_at }
```

A séma forrása az Alembic-migráció (`migrations/versions/0001_initial.py`); egy
integrációs teszt ellenőrzi, hogy az ORM-modellek és a migrált séma megegyeznek, és hogy a
migráció le- és újra felfuttatható.

## API

Azonosítás: `X-API-Key` header (kivéve a health- és metrika-végpontokat). Minden kulcs
csak a saját monitorjait látja; más kulcs erőforrása `404`.

| Metódus és útvonal | Leírás |
|---|---|
| `POST /monitors` | Létrehozás (validálás: séma, allowlist, minimális intervallum) |
| `GET /monitors`, `GET /monitors/{id}` | Lista; részletek: állapot, 24 órás uptime %, utolsó ellenőrzés |
| `PATCH /monitors/{id}`, `DELETE /monitors/{id}` | Módosítás, törlés |
| `GET /monitors/{id}/checks?limit=` | Ellenőrzési előzmények |
| `GET /monitors/{id}/incidents`, `GET /incidents?open=true` | Incidensek |
| `GET /deliveries?status=failed` | Webhook-kézbesítések (a dead letterek is) |
| `POST /deliveries/{id}/retry` | Egy `failed` kézbesítés újraküldése |
| `GET /healthz`, `GET /readyz`, `GET /metrics` | Liveness, readiness (DB + Redis), Prometheus |

Hibák: egységesen `{"detail": ...}`; `400` (nem engedélyezett cél), `401`, `404`,
`409` (nem `failed` kézbesítés újraküldése), `422` (validáció).

## A három felhasználói folyamat

Mindhármat automatizált e2e teszt igazolja a futó rendszer ellen
(`tests/e2e/test_flows.py`), a CI `e2e` jobjában is.

### 1. Monitor felvétele és állapot lekérdezése

```mermaid
sequenceDiagram
    actor U as Felhasználó
    participant A as api
    participant D as PostgreSQL
    participant S as scheduler
    participant W as worker
    participant T as demo-target
    U->>A: POST /monitors {url, interval_seconds}
    A->>A: validálás (allowlist, intervallum)
    A->>D: INSERT monitors (status=unknown, next_check_at=now)
    A-->>U: 201 {id, status: "unknown"}
    S->>D: esedékes monitorok (SKIP LOCKED) + lease
    S->>W: run_check (Redis-en át)
    W->>T: GET /
    T-->>W: 200
    W->>D: INSERT check_results, status=up
    U->>A: GET /monitors/{id}
    A-->>U: 200 {status: "up", uptime_24h_percent: 100, last_check: {...}}
```

Teszt: `test_flow_1_create_monitor_and_read_status`.

### 2. Kiesés észlelése és riasztás

```mermaid
sequenceDiagram
    actor U as Felhasználó
    participant T as demo-target
    participant W as worker
    participant D as PostgreSQL
    participant S as scheduler
    participant H as webhook-sink
    U->>T: POST /state {"up": false}
    loop failure_threshold alkalommal
        W->>T: GET /
        T-->>W: 503
        W->>D: check_results (ok=false), consecutive_failures++
    end
    W->>D: status=down, INSERT incidents (ON CONFLICT DO NOTHING), INSERT webhook_deliveries
    S->>D: esedékes kézbesítések + lease
    S->>W: deliver_webhook
    W->>H: POST /hooks (X-Orszem-Event: incident.opened)
    H-->>W: 200
    W->>D: delivery = succeeded
    U->>T: POST /state {"up": true}
    W->>T: GET /
    T-->>W: 200
    W->>D: status=up, incidents.resolved_at=now, új kézbesítés
    W->>H: POST /hooks (incident.resolved)
```

Teszt: `test_flow_2_outage_opens_incident_and_recovery_resolves_it` – azt is ellenőrzi,
hogy hosszabb kiesés alatt sem nyílik második incidens.

### 3. Hiba- és helyreállítási útvonal: a webhook-fogadó kiesése

```mermaid
sequenceDiagram
    actor U as Felhasználó / üzemeltető
    participant A as api
    participant W as worker
    participant D as PostgreSQL
    participant H as webhook-sink
    Note over H: hibázó mód: minden kérésre 500
    W->>H: POST /hooks (incident.opened)
    H-->>W: 500
    W->>D: attempts=1, next_attempt_at = now + base·2¹
    Note over W,D: újrapróbálások exponenciális visszalépéssel
    W->>H: POST /hooks
    H-->>W: 500
    W->>D: attempts = max → status=failed (dead letter)
    U->>A: GET /deliveries?status=failed
    A-->>U: [{id, attempts, last_error: "HTTP 500"}]
    Note over H: a fogadó helyreáll
    U->>A: POST /deliveries/{id}/retry
    A->>D: status=pending, attempts=0, next_attempt_at=now
    A-->>U: 200 {status: "pending"}
    W->>H: POST /hooks
    H-->>W: 200
    W->>D: status=succeeded
```

Teszt: `test_flow_3_failed_webhook_is_dead_lettered_and_can_be_redelivered`.
Üzemeltetési oldal: [runbooks/webhook-dlq.md](runbooks/webhook-dlq.md), kipróbálva:
[evidence/drill-webhook.txt](evidence/drill-webhook.txt).

## Telepítési nézet

```mermaid
flowchart TB
    dev([Fejlesztő]) -- git push --> gh[GitHub: main]
    gh --> ci[GitHub Actions CI<br/>lint · teszt · gitleaks · manifestek · e2e]
    ci -- "Trivy-kapu, SBOM, cosign" --> ghcr[(GHCR<br/>sha-xxxxxxx)]
    ci -- "values-dev.yaml tag commit" --> gh
    tag([git tag vX.Y.Z]) --> rel[Release workflow<br/>újracímkézés + PR]
    rel -- "PR: values-prod.yaml" --> gh
    subgraph kind [kind cluster – OpenTofu hozza létre]
        argo[Argo CD] --> devns[orszem-dev]
        argo --> prodns[orszem-prod]
        mon[kube-prometheus-stack]
    end
    gh -. "Git az igazság forrása" .-> argo
    ghcr -. image pull .-> devns
    ghcr -. image pull .-> prodns
    mon -. scrape .-> devns
    mon -. scrape .-> prodns
```

Rétegek és eszközök ([ADR-0008](adr/0008-retegek-ansible-tofu-argocd.md)):
Ansible készíti elő a gépet, OpenTofu hozza létre a clustert, a platformot és a titkokat,
az Argo CD telepíti az alkalmazást a Gitből. A két környezet (`orszem-dev`, `orszem-prod`)
ugyanabban a clusterben, külön névtérben, külön titkokkal és values-fájllal fut
([ADR-0004](adr/0004-kind-helm-dev-prod.md)).

### Telepítési sorrend a clusterben

A sémamigráció nem Helm `pre-install` hook, hanem Argo CD **Sync hook** hullámokkal:

| Hullám | Erőforrások |
|---|---|
| −1 | ConfigMap, PostgreSQL (StatefulSet + PVC), Redis |
| 0 | migrációs Job (`alembic upgrade head` + bootstrap API-kulcs) |
| 1 | api, scheduler, worker, demo-szolgáltatások, mentő CronJob |

Emellett minden alkalmazás-pod `wait-for-schema` initContainere megvárja, hogy a DB az
image-hez tartozó migrációs verzión álljon; így a sorrend a telepítés módjától függetlenül
helyes. A migrációk „bővítő” jellegűek kell legyenek (új oszlop, új tábla), mert frissítés
közben a régi verziójú podok az új sémán futnak tovább.
