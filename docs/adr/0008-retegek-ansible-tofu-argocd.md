# ADR-0008: Rétegek: Ansible → OpenTofu → Argo CD

**Állapot:** elfogadva

## Kontextus
Három különböző dolgot kell kódból kezelni: a fejlesztői gép eszközeit, a clustert a
platformszolgáltatásokkal, és magát az alkalmazást. Ezek életciklusa és természete eltér.

## Döntés
Minden eszköz azt a réteget kezeli, amire való:

| Réteg | Eszköz | Mit kezel | Miért ez |
|---|---|---|---|
| Gép | **Ansible** (`infra/ansible`) | Docker, kind, kubectl, helm, OpenTofu, k6, uv – pinnelt verzióval, ellenőrzőösszeggel | Csomagok és binárisok idempotens telepítése egy operációs rendszeren: konfigurációkezelési feladat |
| Cluster és platform | **OpenTofu** (`infra/tofu`) | kind cluster, névterek, Argo CD, kube-prometheus-stack, titkok | Erőforrások létrehozása állapotkövetéssel és függőségi gráffal: IaC-feladat |
| Alkalmazás | **Argo CD** (`deploy/gitops`) | Az Őrszem Helm chartja a két környezetben | Folyamatos egyeztetés a Gittel, látható állapot, Git-alapú rollback |

## Következmények
- A rétegek egymásra épülnek, de külön futtathatók: `ansible-playbook` → `make cluster` →
  `make apps`.
- **A provider-konfiguráció buktatója:** a `helm` és a `kubernetes` provider a
  `kind_cluster` kimeneteiből kapja a kapcsolódási adatokat, amelyek az első futáskor még
  nem léteznek. Ezért a `make cluster` két lépésben alkalmaz: előbb
  `-target=kind_cluster.this`, utána a teljes konfiguráció.
- **Az Argo Application-öket nem az OpenTofu hozza létre.** A `kubernetes_manifest`
  erőforrásnak már a tervezéskor (plan) ismernie kell a CRD-t, az `Application` CRD-t
  viszont ugyanez az apply telepíti az Argo CD charttal – egy lépésben ez nem megy.
  Ráadásul az Application az alkalmazásréteg része. Ezért `make apps`
  (`kubectl apply -f deploy/gitops/`) hozza létre őket.
- A verziók rögzítettek: provider-lockfile (`.terraform.lock.hcl`), chartverziók
  változóként, a node image címkéje, az Ansible-ben minden eszköz verziója.
- Az Ansible idempotenciáját bizonyíték igazolja (második futás `changed=0`):
  [evidence/ansible-idempotency.txt](../evidence/ansible-idempotency.txt).

## Elvetett alternatívák
- **Minden Ansible-lel:** a cluster-erőforrásokhoz nincs állapotkövetése és terve
  (`plan`), a törlés és a drift kezelése kézi lenne.
- **Minden OpenTofuval:** a gép csomagjainak telepítésére nem való, az alkalmazás
  telepítése pedig elveszítené a folyamatos egyeztetést és a Git-alapú rollbacket.
- **Shell-szkriptek:** nem idempotensek, és nem deklaratívak.
