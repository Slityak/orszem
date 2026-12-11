# Bizonyítékok

Minden állításhoz, amit a repó tesz, itt van a hozzá tartozó futási kimenet. A fájlokat
a `scripts/` mappa szkriptjei állították elő (a fejléc megadja, melyik), a kind clusteren
(`orszem-dev`, `orszem-prod`), 2026. december 11-én.

## Összefoglaló

| Mit bizonyít | Fájl | Eredmény |
|---|---|---|
| Friss clone-ból elindul és az e2e zöld | [clean-room.txt](clean-room.txt) | `make e2e` sikeres a GitHubról frissen klónozott repón |
| Az image aláírt, SBOM-tanúsítvánnyal | [cosign-verify.txt](cosign-verify.txt) | `cosign verify` és `verify-attestation` sikeres; SBOM: 147 csomag |
| A Trivy-kapu valódi hibát fogott | [trivy-before-base-upgrade.txt](trivy-before-base-upgrade.txt) | 16 csomagban javítható HIGH/CRITICAL az alap-image-ben → javítva a Dockerfile-ban |
| Az Ansible idempotens | [ansible-idempotency.txt](ansible-idempotency.txt) | 2. futás: `changed=0`, `failed=0` |
| Kiadás és előléptetés prodba | [release-v1.0.0.txt](release-v1.0.0.txt) | a `v1.0.0` ugyanazt az image-manifestet tartalmazza, ami a devben futott; aláírva; a prod a kiadás után `Synced/Healthy` a `v1.0.0`-n |
| Javítókiadás | [release-v1.0.1.txt](release-v1.0.1.txt) | a `pip` nélküli image `v1.0.1`-ként prodban; aláírva |
| A Trivy-találatok a GitHub Security fülén | [code-scanning.txt](code-scanning.txt) | 6 nyitott (MEDIUM/LOW, mind a `pip`-ben) → a `pip` eltávolítása után 0 |
| A cluster állapota (Argo, podok, monitoring) | [cluster-state.txt](cluster-state.txt) | dev és prod `Synced/Healthy`; scrape-célok `up`; szabályok betöltve |
| Terheléses teszt – prod | [k6-summary-prod.txt](k6-summary-prod.txt), [.json](k6-summary-prod.json) | 130 kérés/s, hiba 0%, p95 150 ms → **küszöbök teljesülnek** |
| Terheléses teszt – dev | [k6-summary-dev.txt](k6-summary-dev.txt), [.json](k6-summary-dev.json) | 25 kérés/s, hiba 0%, p95 1080 ms → **latencia-küszöb sérül** (lásd lent) |
| Hibás release és GitOps-rollback | [drill-rollback.txt](drill-rollback.txt) | 0 sikertelen kérés; helyreállás a reverttől 27 s |
| Vészhelyzeti rollback Argo history-ból | [argocd-emergency-rollback.txt](argocd-emergency-rollback.txt) | auto-sync mellett elutasítva; kikapcsolva működik; visszakapcsolva a Git nyer |
| Adatvesztés és visszaállítás | [drill-restore.txt](drill-restore.txt) | RTO 5,8 s; a mentés utáni 1 sor veszett el (RPO) |
| Webhook-fogadó kiesése, dead letter, újraküldés | [drill-webhook.txt](drill-webhook.txt) | 4 kísérlet után `failed`; kézi retry után 1,1 s alatt `succeeded` |
| Worker-kiesés | [drill-worker.txt](drill-worker.txt) | 14,3 s kimaradás, 18,9 s alatt magától helyreáll, adatvesztés nincs |

## Képernyőképek

A képeket headless böngésző készítette a futó clusterről és a GitHub nyilvános oldalairól
(2026. december 11.).

| Kép | Mit mutat |
|---|---|
| [argocd-applications.png](img/argocd-applications.png) | Mindkét alkalmazás `Healthy` / `Synced`, automatikus szinkronnal |
| [argocd-orszem-prod-tree.png](img/argocd-orszem-prod-tree.png), [dev](img/argocd-orszem-dev-tree.png) | Erőforrásfa: Deploymentek, ReplicaSetek, podok |
| [argocd-orszem-prod-history.png](img/argocd-orszem-prod-history.png), [dev](img/argocd-orszem-dev-history.png) | Telepítési előzmény: az előléptető commitok (`prod -> v0.9.0`, `v1.0.0`, `v1.0.1`), „automated sync policy” |
| [grafana-orszem-prod.png](img/grafana-orszem-prod.png) | Az „Őrszem” dashboard a prodról: SLO-panelek, hibakeret, kérésráta, latencia, ellenőrzések |
| [grafana-orszem-dev.png](img/grafana-orszem-dev.png) | Ugyanez a devről: látszanak a gyakorlatok (k6 alatti latencia, check-lag csúcs a worker kilövésekor, webhook-újrapróbálások) |
| [grafana-alert-rules.png](img/grafana-alert-rules.png) | A betöltött riasztási és recording szabályok mindkét környezetre |
| [github-actions.png](img/github-actions.png) | A workflow-futások listája |
| [github-actions-ci-run.png](img/github-actions-ci-run.png) | Egy zöld CI-futás: lint, test, secrets-scan, manifests, e2e → publish |
| [github-actions-release-run.png](img/github-actions-release-run.png) | A `v1.0.0` release-futás |
| [github-release-v1.0.0.png](img/github-release-v1.0.0.png) | GitHub Release az SBOM-csatolmánnyal |
| [github-releases.png](img/github-releases.png) | A kiadások listája (`v0.9.0`, `v1.0.0`, `v1.0.1`) |
| [github-package-ghcr.png](img/github-package-ghcr.png) | Az image a GHCR-ben (`sha-…` és verziótagek) |

A Security fül (code scanning) csak bejelentkezve látható, ezért arról képernyőkép helyett
az API kimenete áll itt: [code-scanning.txt](code-scanning.txt).

## Terheléses teszt: értékelés

A teszt (`loadtest/api-load.js`): 20 virtuális felhasználó, 2 perc, vegyes olvasó forgalom
(`GET /monitors` 40%, `GET /monitors/{id}` 30%, `GET /monitors/{id}/checks` 30%),
0,1 s gondolkodási idővel. A küszöbök az SLO-kból jönnek: hibaarány < 0,5%, p95 < 300 ms.
A k6 a clusteren belül, podból fut a Service ellen – nem port-forwardon át, mert az
egyetlen podra kötne, és maga is szűk keresztmetszet lenne.

| Környezet | API-kapacitás | Kérés/s | Hibaarány | Medián | p95 | Küszöbök |
|---|---|---|---|---|---|---|
| `orszem-prod` | 2 replika × 1 CPU | 130,5 | 0,000% | 29,5 ms | 150,0 ms | teljesül |
| `orszem-dev` | 1 replika × 0,5 CPU | 25,4 | 0,000% | 630,0 ms | 1080,1 ms | **latencia sérül** |

**Megállapítás:** a dev eredménye nem hiba a kódban, hanem telítődés. A teszt alatt az
API-konténer végig a 0,5 magos CPU-korlátján állt, a CPU-időszeletek 100%-ában fojtva
(`container_cpu_cfs_throttled_periods_total`), a szerveroldali p95 pedig megegyezett a
kliensoldalival – vagyis a késés a podban keletkezett, nem a hálózaton. Egy kérés
kiszolgálása nagyjából 10 ms CPU-időt igényel (szinkron FastAPI + ORM), így egy mag
kb. 80–100 kérés/s-ot bír; a dev fél magja ennek a harmada, miközben a teszt ennél
többet kér.

Következmények:
- **A prod méretezése megfelel az SLO-nak** ennél a terhelésnél, kb. kétszeres tartalékkal
  a latenciában.
- **A dev szándékosan alulméretezett**; az SLO a prodra vonatkozik. A dev-mérést azért
  hagytuk meg bizonyítékként, mert megmutatja a kapacitás határát és azt, hogy a
  telítődés hogyan látszik a metrikákban.
- A hiba mindkét esetben 0%: a rendszer túlterhelve is lassul, nem hibázik.
- Skálázni replikákkal lehet (a szűk keresztmetszet a CPU, az állapot a DB-ben van);
  következő lépés egy HorizontalPodAutoscaler lenne a CPU-kihasználtságra.

## Helyreállítási gyakorlatok: mért értékek

| Gyakorlat | Észlelés | Helyreállítás | Adatvesztés |
|---|---|---|---|
| Hibás release (dev) | a rollout nem készül el; Argo `Progressing` | 27 s a `git revert` pusholásától | nincs; 0 sikertelen kérés |
| Adatvesztés (`DROP TABLE monitors`) | API `500`; a `/readyz` nem jelzi | **RTO 5,8 s** (pg_restore Job) | **RPO = a mentés óta eltelt idő** (a gyakorlatban 5,7 s; ütemezett mentésnél devben ≤ 1 óra, prodban ≤ 1 nap) |
| Webhook-fogadó kiesése | `GET /deliveries?status=failed`; `OrszemWebhookDeadLettered` | 1,1 s a kézi retry után | nincs (a kézbesítés megmarad a DB-ben) |
| Worker pod kilövése | a frissesség-SLI visszaesik (5 perces ablakban 95,6%) | 18,9 s, beavatkozás nélkül | nincs; 14,3 s-nyi ellenőrzés kimarad |

Megfigyelések, amelyek a gyakorlatokból jöttek:
- **A readiness nem lát adatvesztést:** az eldobott tábla után a `/readyz` 200-at adott,
  mert csak a kapcsolatot ellenőrzi. Az elérhetőség-SLI (5xx-arány) viszont azonnal jelez.
- **A worker-kiesés a hibakeretet fogyasztja:** egyetlen worker-replikánál (dev) egy
  pod-újraindulás ~15 s kimaradás; a prod két replikával ezt elfedi.
- **A megakadt rolloutra nincs riasztás** – ez a postmortem első teendője.

Részletek: [postmortem](../postmortem/2026-12-11-hibas-release-dev.md),
runbookok: [rollback](../runbooks/rollback.md), [db-restore](../runbooks/db-restore.md),
[webhook-dlq](../runbooks/webhook-dlq.md).
