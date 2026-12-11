# ADR-0010: PostgreSQL saját StatefulSettel és `pg_dump` mentéssel

**Állapot:** elfogadva

## Kontextus
A rendszernek tartós adattárolás kell, és bizonyítani kell tudni, hogy adatvesztés után
visszaállítható. Mindezt egy helyi clusteren, egy főnek érthető és elmagyarázható módon.

## Döntés
- A PostgreSQL 16 a chart része: egy replikás **StatefulSet** PVC-vel és headless
  Service-szel, a hivatalos `postgres:16-alpine` image-ből, nem root felhasználóként,
  írásvédett gyökér-fájlrendszerrel.
- **Mentés:** `pg_dump --format=custom` CronJob egy külön mentés-PVC-re, megtartási
  darabszámmal (`backup.retain`). A mentés előbb ideiglenes névre készül, és csak siker
  esetén kapja meg a végleges nevét.
- **Visszaállítás:** `pg_restore --clean --if-exists --single-transaction` egy Jobból
  (`scripts/restore-job.yaml`), a runbook szerint.

## Következmények
- A megoldás minden eleme néhány tucat sor YAML, és a visszaállítás ténylegesen ki van
  próbálva, mért RTO-val: [runbooks/db-restore.md](../runbooks/db-restore.md),
  [evidence/drill-restore.txt](../evidence/drill-restore.txt).
- **RPO = a mentések közti idő** (devben 1 óra, prodban 1 nap): a logikai mentés nem ad
  időpontra visszaállítást (PITR). Ennél kisebb RPO-hoz WAL-archiválás kellene.
- Egy replika: a node vagy a pod kiesése alatt az adatbázis nem érhető el (az API
  `/readyz` 503-at ad, a podok kikerülnek a forgalomból). Magas rendelkezésre állás nincs.
- A mentés ugyanazon a clusteren van, mint az adat: a cluster elvesztése ellen nem véd;
  élesben külső tárolóra kellene másolni.

## Elvetett alternatívák
- **Bitnami PostgreSQL chart:** a Bitnami image-ek ingyenes elérhetősége bizonytalanná
  vált, ami a reprodukálhatóságot veszélyeztetné; a saját StatefulSet a hivatalos
  image-re épül.
- **CloudNativePG operátor:** replikációt, PITR-t és automatikus failovert ad – éles
  rendszerhez jó választás, ide túlméretezett, és elrejtené azt, amit itt éppen meg kell
  mutatni és el kell tudni magyarázni.
- **SQLite vagy fájl:** nincs `SKIP LOCKED`, és több folyamat (api, scheduler, worker)
  párhuzamos írásához nem alkalmas.
