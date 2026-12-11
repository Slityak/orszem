# Runbook: hibás release visszaállítása

**Mikor:** egy új verzió telepítése után a rollout nem készül el, az Argo CD alkalmazás
`Progressing`/`Degraded` állapotban ragad, vagy az `OrszemAvailabilityBurnRate*` riasztás
szól egy friss telepítés után.

**Kipróbálva:** [evidence/drill-rollback.txt](../evidence/drill-rollback.txt),
`make drill-rollback`. Tanulságok: [postmortem](../postmortem/).

## 1. Helyzetfelmérés (1–2 perc)

```bash
kubectl -n argocd get applications.argoproj.io            # szinkron- és egészségi állapot
kubectl -n orszem-dev rollout status deploy/orszem-api --timeout=20s
kubectl -n orszem-dev get pods                            # melyik pod nem kész, miért
kubectl -n orszem-dev describe pod <pod> | tail -n 20     # események: probe, image pull
git log --oneline -n 5 -- deploy/helm/orszem/             # mi változott utoljára
```

Az API `maxUnavailable: 0` stratégiával frissül: amíg az új podok nem készek, a régiek
kiszolgálnak. Egy elakadt rollout tehát **nem kiesés** – van idő a helyes visszaállításra.

## 2. Elsődleges út: rollback Gitben (`git revert`)

A telepített állapot forrása a Git, ezért a visszaállítás is commit:

```bash
git revert <a hibás commit>     # pl. a tagváltó vagy konfigurációs commit
git push origin main
```

Az Argo CD legkésőbb 30 másodpercen belül észleli és visszaszinkronizál; azonnalra:

```bash
kubectl -n argocd annotate applications.argoproj.io orszem-dev argocd.argoproj.io/refresh=normal --overwrite
```

Prod esetén ugyanez a release-PR merge commitjának revertjével.

Ellenőrzés:

```bash
kubectl -n argocd get applications.argoproj.io            # Synced / Healthy
kubectl -n orszem-dev rollout status deploy/orszem-api
```

## 3. Vészhelyzeti út: Argo CD history

Ha a Git nem érhető el, vagy azonnal kell visszalépni:

```bash
argocd app history orszem-dev
argocd app set orszem-dev --sync-policy none     # ELŐBB az auto-sync kikapcsolása!
argocd app rollback orszem-dev <history id>
```

> **Figyelem:** automatikus szinkron (és `selfHeal`) mellett a rollback önmagában nem
> tartós. Az Argo CD a következő egyeztetéskor visszaírja a Git szerinti – vagyis a
> hibás – állapotot; az `argocd app rollback` ezért auto-sync mellett el is utasítja a
> kérést. Előbb ki kell kapcsolni az auto-syncet, a végén pedig a Gitet is rendbe kell
> tenni (revert), és visszakapcsolni:
> `argocd app set orszem-dev --sync-policy automated --auto-prune --self-heal`.

Az `argocd` CLI nélkül ugyanez a webes felületen: App details → History and rollback.

## 4. Sémamigráció esetén

A rollback a kódot állítja vissza, a sémát nem. A migrációk ezért bővítő jellegűek (új
tábla, új oszlop): a régi kód az új sémán is fut. Ha mégis vissza kell lépni a sémával:
`alembic downgrade <revision>` az előző image-ből, mentés után
([db-restore.md](db-restore.md)).

## 5. Utómunka

- A hibás változtatás javítása külön commitban, a CI-n át.
- Blameless postmortem, ha a hiba felhasználót érintett vagy a folyamat hiányosságára
  mutat rá.
