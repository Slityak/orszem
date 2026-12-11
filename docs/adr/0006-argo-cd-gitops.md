# ADR-0006: Argo CD (GitOps)

**Állapot:** elfogadva

## Kontextus
A telepítésnek követhetőnek és visszafordíthatónak kell lennie: látszódjon, mi fut, miért
az fut, és hogyan lehet az előző állapotra visszatérni.

## Döntés
Az alkalmazást az **Argo CD** telepíti a Git `main` ágából (`deploy/gitops/`), automatikus
szinkronnal (`prune`, `selfHeal`). A CI nem fér hozzá a clusterhez: a „telepítés” egy
commit, amely átírja az `image.tag` értékét a megfelelő values-fájlban.

- **dev:** a CI publish jobja commitol minden zöld main-build után.
- **prod:** `vX.Y.Z` tagre a release workflow PR-t nyit; a merge a telepítés.
- **Rollback:** a tagváltó commit `git revert`-je; az Argo visszaszinkronizál.

## Következmények
- A Git-előzmény a telepítési napló: minden verzióváltásnak van szerzője, ideje, oka.
- A CI-nak nincs cluster-hitelesítő adata (pull-alapú modell), és a cluster helyben, a
  tűzfal mögött is működik.
- **Fontos megfigyelés a vészhelyzeti rollbackről:** automatikus szinkron mellett az
  `argocd app rollback` önmagában nem tartós – az Argo a következő körben visszaírja a
  Git szerinti állapotot. Előbb ki kell kapcsolni az auto-syncet; részletek és a kipróbált
  lépések: [runbooks/rollback.md](../runbooks/rollback.md).
- **A sémamigráció Sync hook, nem PreSync:** a PostgreSQL ugyanabban a chartban van, a
  PreSync hook pedig a többi erőforrás előtt futna, vagyis az első telepítéskor nem
  létező adatbázisra várna. A sorrendet sync-hullámok és a podok `wait-for-schema`
  initContainere biztosítja (lásd [architecture.md](../architecture.md)).
- **A mentés PVC-je nem számít bele az egészségbe:** a kind tárolóosztálya csak az első
  fogyasztó podnál köti be a kötetet, addig a PVC `Pending`. Ez az első szinkront
  holtpontra vitte; a megoldás a `ignore-healthcheck` annotáció és a késői hullám.
- Az Argo Application-öket nem az OpenTofu hozza létre (lásd ADR-0008).

## Elvetett alternatívák
- **Flux:** egyenértékű GitOps-eszköz; az Argo CD mellett a webes felület szólt, amelyen
  a szinkronállapot, az erőforrásfa és a history jól bemutatható.
- **Push-alapú telepítés a CI-ból (`helm upgrade`):** a CI-nak cluster-hozzáférés kellene,
  ami egy helyi kind clusternél nem megoldható, és a tényleges állapot elcsúszhatna a
  Gittől.
