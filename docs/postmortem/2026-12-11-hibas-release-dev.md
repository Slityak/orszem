# Postmortem: hibás readiness probe-bal kiadott release a dev környezetben

**Dátum:** 2026. december 11. · **Környezet:** `orszem-dev` · **Jelleg:** tervezett
gyakorlat (`make drill-rollback`) · **Szemlélet:** blameless – a kérdés nem az, hogy ki
hibázott, hanem hogy a rendszer és a folyamat hogyan engedte át a hibát, és mit lehet
ezen javítani.

Nyers adatok: [evidence/drill-rollback.txt](../evidence/drill-rollback.txt).

## Összefoglaló

Egy konfigurációs változtatás (`values-dev.yaml`) az API readiness probe-ját nem létező
útvonalra állította. A változtatás a `main` ágra került, az Argo CD automatikusan
telepítette. Az új API-pod soha nem lett kész, a rollout megakadt. Felhasználói hatás nem
volt: a `maxUnavailable: 0` stratégia miatt a régi pod végig kiszolgált. A hibát a commit
`git revert`-je javította; a rendszer a revert pusholása után 27 másodperccel újra
`Synced/Healthy` állapotban volt.

## Hatás

| | |
|---|---|
| Sikertelen felhasználói kérés | **0** (186 kérésből 186 sikeres a gyakorlat alatt, 0,5 másodpercenként mérve) |
| A hibás release élettartama | 95 s (pushtól a helyreállásig) |
| Helyreállítási idő a döntéstől | 27 s (revert push → `Synced/Healthy`) |
| Csökkent redundancia | A hibás release alatt a rollout félbe volt hagyva: további telepítés nem mehetett volna ki, és a régi pod kiesése esetén nem lett volna kész tartalék |
| Hibakeret-fogyás | Nincs (elérhetőség- és latencia-SLI érintetlen) |

## Idővonal (UTC)

| Idő | Esemény |
|---|---|
| 13:05:57 | A hibás commit (`141eaca`) a `main` ágra kerül |
| 13:05:59 | Az Argo CD észleli az új revíziót, szinkronizálni kezd |
| 13:06:19 | Az Argo CD telepíti a változást; új ReplicaSet indul 1 poddal |
| 13:06:19 – 13:07:05 | Az új pod `Running`, de `0/1 READY` (a readiness probe 404-et kap); a régi pod kiszolgál; az Argo állapota `Synced/Progressing` |
| 13:07:04 | `kubectl rollout status` időtúllépés – a rollout nem készült el |
| 13:07:08 | Döntés: rollback; a revert commit (`e60b3c6`) a `main` ágra kerül |
| 13:07:31 | Az Argo CD telepíti a revertet; a hibás pod leáll |
| 13:07:33 | `Synced/Healthy`; a rollout kész |

## Kiváltó ok

A readiness probe útvonala konfigurálható érték (`api.readinessPath`), és semmi nem
ellenőrizte telepítés előtt, hogy az útvonal létezik-e az alkalmazásban. A CI `manifests`
jobja (helm lint, kubeconform) csak azt vizsgálja, hogy a manifest szintaktikailag és
sémája szerint érvényes – egy rossz útvonal érvényes manifest. Az e2e teszt a
Compose-környezetben fut, amely nem a Helm chart probe-jait használja.

Hozzájáruló tényező: a dev környezetbe a `main` ágról review és várakozás nélkül,
automatikusan megy ki minden változás. Ez devben szándékos (gyors visszajelzés), de azt
jelenti, hogy a konfigurációs hibák első „tesztje” maga a telepítés.

## Mi működött jól

- **A rollout-stratégia megvédte a felhasználókat.** A `maxUnavailable: 0` miatt a régi
  pod addig maradt, amíg az új nem lett kész – vagyis végig. Nulla hibás kérés.
- **A readiness probe azt tette, amire való:** a nem kész pod nem kapott forgalmat.
- **A GitOps-rollback gyors és egyértelmű volt:** egy `git revert`, és nem kellett tudni,
  mi volt az előző állapot – a Git tudta. Az Argo CD history és a Git-előzmény együtt
  pontos naplót ad arról, mi és mikor futott.
- **A runbook lépései működtek**, beleértve a vészhelyzeti utat is: kipróbáltuk, hogy az
  `argocd app rollback` auto-sync mellett elutasításra kerül, és hogy az auto-sync
  visszakapcsolása visszaírja a Git szerinti állapotot
  ([evidence/argocd-emergency-rollback.txt](../evidence/argocd-emergency-rollback.txt)).

## Mi nem működött jól

- **Semmi nem jelzett.** A hibát az vette észre, aki a telepítést figyelte. Riasztás nem
  szólt, mert a meglévő riasztások a felhasználói hatást nézik (burn rate), az pedig nem
  volt. Egy megakadt rollout viszont önmagában is beavatkozást igényel.
- **Az Argo CD `Progressing` állapota nem különbözteti meg** a „még folyamatban” és a
  „megakadt” telepítést; a Deployment `progressDeadlineSeconds` (120 s) lejárta után
  váltana `Degraded`-re – a gyakorlat ennél hamarabb véget ért.
- **A hiba csak telepítés után derült ki**, pedig statikusan is megfogható lett volna.
- **Szerencse is kellett:** devben egyetlen API-replika fut. Ha a régi pod a hibás
  release alatt újraindul (pl. node-kiesés), nincs kész pod, és a hatás teljes kiesés.

## Teendők

| # | Teendő | Típus | Állapot |
|---|---|---|---|
| 1 | Riasztás megakadt rolloutra: `kube_deployment_status_condition{condition="Progressing",status="false"}` vagy tartósan `updated_replicas < replicas` | észlelés | nyitott |
| 2 | Argo CD értesítés `Degraded`/tartós `Progressing` állapotra (argocd-notifications) | észlelés | nyitott |
| 3 | CI-ellenőrzés: a chartból renderelt probe-útvonalak szerepeljenek az alkalmazás OpenAPI-leírásában | megelőzés | nyitott |
| 4 | A Helm chart „füsttesztje” a CI-ban ideiglenes kind clusteren (`helm install --wait`), hogy a probe-ok a telepítés előtt kipróbálódjanak | megelőzés | nyitott |
| 5 | A rollback-runbook kiegészítése az auto-sync és a history-rollback ütközésével | folyamat | **kész** ([rollback.md](../runbooks/rollback.md)) |
| 6 | A `readinessPath` értékhez megjegyzés a `values.yaml`-ben arról, hogy mire való | megelőzés | **kész** |

## Tanulság

A védelem rétegei közül a legutolsó – a rollout-stratégia – fogta meg a hibát, és az jól
működött. A korábbi rétegek (statikus ellenőrzés, telepítés előtti teszt, riasztás)
viszont nem léteztek erre a hibatípusra. A cél nem az, hogy soha ne kerüljön ki hibás
konfiguráció, hanem hogy előbb vegye észre egy gép, mint egy ember.
