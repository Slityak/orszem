# Runbook: adatbázis visszaállítása mentésből

**Mikor:** adatvesztés vagy adatsérülés (eldobott tábla, hibás migráció, tömeges hibás
törlés). Tünet: az API 500-at ad adatbázis-hibával, miközben a `/readyz` rendben lehet
(a kapcsolat él, csak az adat hiányzik).

**Kipróbálva:** [evidence/drill-restore.txt](../evidence/drill-restore.txt),
`make drill-restore` – a mért RTO és RPO ott szerepel.

## Mit ad a mentés?

- `pg_dump --format=custom` CronJob (`orszem-backup`) a `orszem-backup` PVC-re;
  devben óránként, prodban naponta, megtartási darabszámmal.
- **RPO = az utolsó mentés óta eltelt idő.** Ami a mentés után keletkezett, elvész.
- A visszaállítás a teljes adatbázist a mentés állapotára hozza.

## Lépések

```bash
NS=orszem-dev   # vagy orszem-prod
```

1. **Állítsd meg a további kárt.** Ha a hibát egy release okozta, előbb azt állítsd vissza
   ([rollback.md](rollback.md)).

2. **Nézd meg, milyen mentések vannak.** A legutóbbi mentő Job naplója felsorolja őket:

   ```bash
   kubectl -n $NS get jobs -l app.kubernetes.io/component=backup
   kubectl -n $NS logs job/<legutóbbi mentő job> | tail
   ```

   Ha friss mentés kell a jelenlegi (sérült) állapotról is, készíts egyet, mielőtt
   felülírod – később jól jöhet a vizsgálathoz:

   ```bash
   kubectl -n $NS create job backup-before-restore --from=cronjob/orszem-backup
   ```

3. **Indítsd a visszaállító Jobot** a kiválasztott mentésfájllal:

   ```bash
   sed "s|__DUMP__|orszem-20261211T120000Z.dump|g" scripts/restore-job.yaml | kubectl -n $NS apply -f -
   kubectl -n $NS wait --for=condition=complete job/orszem-restore --timeout=300s
   kubectl -n $NS logs job/orszem-restore
   ```

   A Job `pg_restore --clean --if-exists --single-transaction` paranccsal dolgozik: a
   meglévő objektumokat eldobja és újra létrehozza, egyetlen tranzakcióban – vagy a teljes
   visszaállítás sikerül, vagy semmi nem változik.

   Az alkalmazást nem kell leállítani (és GitOps alatt a kézi leskálázást az Argo CD
   `selfHeal` úgyis visszaírná). A visszaállítás idejére a kérések hibát adhatnak.

4. **Ellenőrizd az API-n keresztül**, ne csak az adatbázisban:

   ```bash
   kubectl -n $NS port-forward svc/orszem-api 8000:8000 &
   KEY=$(kubectl -n $NS get secret orszem-secrets -o jsonpath='{.data.BOOTSTRAP_API_KEY}' | base64 -d)
   curl -s -H "X-API-Key: $KEY" localhost:8000/monitors | jq length
   curl -s localhost:8000/readyz
   ```

   Azt is nézd meg, hogy az ellenőrzések újra futnak (a monitorok `last_check` mezője
   frissül).

5. **Számolj be a veszteségről:** a mentés és az incidens közti időszak adatai
   (új monitorok, ellenőrzési eredmények, incidensek) elvesztek – ezt az érintettekkel
   közölni kell.

## Ha a mentés-PVC is elveszett

Akkor nincs miből visszaállítani: a mentés ugyanazon a clusteren van, mint az adat
(ADR-0010 ismert korlátja). Élesben a mentést külső tárolóra kell másolni.
