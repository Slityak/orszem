# ADR-0004: kind, saját Helm chart, dev és prod névtér

**Állapot:** elfogadva

## Kontextus
A feladat deklaratív telepítést, elkülönített környezeteket, verzióváltást és rollbacket
kér, fizetős felhőszolgáltatás nélkül, egy fejlesztői gépen.

## Döntés
- **kind:** a Kubernetes Docker-konténerekben fut, ingyenes, és OpenTofuval
  reprodukálhatóan létrehozható (1 control-plane + 1 worker node).
- **Saját Helm chart** (`deploy/helm/orszem`): a környezetek közti különbség két kis
  values-fájl (`values-dev.yaml`, `values-prod.yaml`); a telepített verzió egyetlen érték
  (`image.tag`), amit a CI, illetve a release PR ír át.
- **Két környezet két névtérben** (`orszem-dev`, `orszem-prod`) ugyanabban a clusterben.
  Mindkettőnek saját adatbázisa, saját (külön generált) titkai és saját konfigurációja van.

## Következmények
- A dev minden zöld main-buildet megkap, a prod csak kiadáskor vált verziót: a
  verzióváltás és a rollback egy-egy Git-commit.
- Az elkülönítés névtér-szintű, nem cluster-szintű: a két környezet osztozik a node-okon
  és a control plane-en. Egy fős, helyben futó projektnél ez tudatos egyszerűsítés; éles
  környezetben külön cluster vagy legalább NetworkPolicy és ResourceQuota kellene.
- A chart minden konténerre beállít liveness/readiness probe-ot, erőforrás-kérést és
  -korlátot, valamint szigorú `securityContext`-et (nem root, írásvédett fájlrendszer,
  minden capability eldobva).
- Az API `RollingUpdate` stratégiája `maxUnavailable: 0`: hibás új verzió esetén a régi
  podok kiszolgálnak tovább (ezt a rollback-gyakorlat méri).

## Elvetett alternatívák
- **Nyers manifestek:** a két környezethez duplikálni kellene őket, a verzióváltás
  kézi szerkesztés lenne.
- **Kustomize:** jó alternatíva overlay-ekkel; a Helm mellett a paraméterezett
  sablonok (pl. a két demo-szolgáltatás egy ciklusból) és a `helm lint` szólt.
- **minikube / k3d:** egyenértékűek; a kindhez van OpenTofu-provider, és a CI-kban is
  elterjedt.
