# AI-használat

## Hogyan készült

A projekt megvalósításához **Claude Code**-ot (Anthropic) használtam, ügynök módban: a
terminálban dolgozott a repón, parancsokat futtatott, és a kimenetek alapján javított.
A specifikációt (a rendszer leírását, a döntések listáját és az elfogadási feltételeket)
előre megírt projektterv rögzítette; az AI ehhez képest tett javaslatokat, és több ponton
a futtatás során derült ki, hogy a terv vagy a saját első megoldása hibás.

Szabályok, amelyeket követtem:

1. **Valódi titok nem került AI-eszközhöz.** A repóban csak `change-me` értékek vannak; a
   clusterben az OpenTofu által generált titkok a gépen maradtak, a szkriptek változóban
   kezelik és nem írják ki őket (a bizonyítékfájlokban csak kulcsnév és hossz szerepel).
2. **Semmi nem számít késznek futtatás nélkül.** Minden generált kód mellé teszt készült
   (92 unit- és integrációs teszt, 3 e2e folyamat), és minden üzemeltetési állítás mögött
   lefuttatott parancs kimenete áll a `docs/evidence/` mappában.
3. **A döntés az enyém.** Az AI javaslatait elfogadtam, módosítottam vagy elutasítottam;
   az alábbi napló mindegyikhez megadja az ellenőrzés módját.
4. **A nem nyilvánvaló döntések a kódban is indokolva vannak** (komment vagy ADR-hivatkozás),
   hogy minden rész elmagyarázható legyen.

## Napló

Döntés: **E** = elfogadva, **M** = módosítva, **X** = elutasítva.

| # | Dátum | Terület | AI-javaslat | Döntés | Ellenőrzés módja | Eredmény |
|---|---|---|---|---|---|---|
| 1 | 12-09 | Ütemezés | Esedékes monitorok kiválasztása `FOR UPDATE SKIP LOCKED`-del, a következő esedékesség előretolása ugyanabban a tranzakcióban (lease) | **E** | `tests/integration/test_scheduler.py`: 4 párhuzamos szál 40 monitoron (`test_parallel_ticks_never_schedule_a_monitor_twice`), nyitott tranzakció melletti második kiválasztás, lease lejárta | Nincs dupla ütemezés; a lease után a monitor újra esedékes |
| 2 | 12-09 | Újrapróbálás | A webhook-újrapróbálásra az RQ beépített `Retry` mechanizmusa | **X** | Tervezési érv + teszt: az állapotnak lekérdezhetőnek és újraindíthatónak kell lennie. `test_failed_attempts_back_off_then_dead_letter`, e2e `test_flow_3_…`, `drill-webhook.txt` | DB-vezérelt újrapróbálás (outbox); a dead letter API-n át látható és újraküldhető (ADR-0003) |
| 3 | 12-09 | Worker | Az alap RQ `Worker` használata | **X** | Az RQ forkol minden feladathoz; a gyerekben növelt Prometheus-számláló elveszne. Ellenőrzés: a clusteren a `orszem_checks_total` és a `orszem_webhook_deliveries_total` a gyakorlatok alatt nőtt (`drill-webhook.txt`: retry=3, failed=1, succeeded=1) | `SimpleWorker`; a metrikák a worker folyamatából jönnek |
| 4 | 12-11 | Worker | Liveness a fő ciklus szívverése alapján, az RQ alapértelmezett időzítésével (az AI saját első változata) | **M** | Compose-ban a tétlen worker 60 s után `unhealthy` lett: az RQ tétlenül csak ~405 másodpercenként ad életjelet. Javítás után 100 s tétlenség mellett `healthy`; regressziós teszt: `test_idle_worker_heartbeats_well_within_liveness_window` | `worker_ttl=30` → életjel 15 másodpercenként; K8s-ben újraindítási hurok lett volna |
| 5 | 12-09 | Biztonság | SSRF-allowlist: host-regex + privát címek tiltása | **M** | `tests/unit/test_allowlist.py` (metaadat-cím, vegyes DNS-feloldás, részleges egyezés), `test_jobs_http.py` | Kiegészítve: a webhook-címre is vonatkozik, a worker minden hívás előtt újra ellenőriz, átirányítást nem követ; a DNS-rebinding korlát dokumentálva (ADR-0005) |
| 6 | 12-09 | Metrikák | A HTTP-metrikák labelje a kérés útvonala | **M** | `test_metrics_use_route_template_not_raw_path`: a `/metrics` kimenetében nincs monitor-azonosító és nincs ismeretlen útvonal | Útvonal-sablon (`/monitors/{monitor_id}`), az ismeretlen útvonal `unmatched` – nincs kardinalitás-robbanás |
| 7 | 12-11 | Titkok | Sealed Secrets a titkok Gitben tárolására | **X** | A cluster kétszer épült újra nulláról `make cluster`-rel (egyszer sérült állapot miatt): a titkok mindkétszer kézi lépés nélkül létrejöttek. Sealed Secrets esetén az új cluster kulcsa nem fejtené vissza a commitolt titkot. gitleaks a teljes előzményen tiszta (CI `secrets-scan`) | Az OpenTofu generálja a titkokat; a Gitben nincs titok (ADR-0007) |
| 8 | 12-11 | Telepítés | A terv szerint a migráció Helm `pre-install,pre-upgrade` hook (Argo CD-ben PreSync) | **X** | A PostgreSQL ugyanabban a chartban van; a PreSync a többi erőforrás előtt fut, vagyis az első telepítéskor nem létező adatbázisra várna. Ellenőrzés: az első Argo-szinkronban a sorrend Postgres → migrációs Job → alkalmazás volt (`cluster-state.txt`, podok kora) | Sync hook hullámokkal + `wait-for-schema` initContainer (ADR-0006) |
| 9 | 12-11 | Telepítés | A mentés PVC-je a korai (−1) sync-hullámban (az AI saját első változata) | **M** | Az első szinkron megakadt: `waiting for healthy state of /PersistentVolumeClaim/orszem-backup` – a kind tárolóosztálya `WaitForFirstConsumer`. Javítás után mindkét környezet `Synced/Healthy` | Késői hullám + `ignore-healthcheck` annotáció, indoklással a sablonban |
| 10 | 12-11 | Monitoring | `serviceMonitorSelectorNilUsesHelmValues: false` a kube-prometheus-stackben | **E** | `cluster-state.txt`: a `up{namespace=~"orszem-.*"}` lekérdezés mindkét névtér api/scheduler/worker célját `up=1`-gyel adja; a recording rule-oknak van értéke | A Prometheus felveszi az Őrszem ServiceMonitorát és szabályait |
| 11 | 12-11 | Ellátási lánc | A terv szerint: push a registrybe, utána Trivy-szkennelés | **M** | CI publish job: build helyben → Trivy-kapu → csak utána push. Helyi futtatás (`trivy image --exit-code 1`) a javítás előtt elbukott: 16 csomag javítható HIGH/CRITICAL (`trivy-before-base-upgrade.txt`), utána `exit 0` | A szkenneletlen image nem kerül a registrybe; a Dockerfile felveszi a Debian biztonsági frissítéseit |
| 12 | 12-11 | CI | `gitleaks-action` helyett a gitleaks CLI, pinnelt verzióval és ellenőrzőösszeggel | **E** | A `secrets-scan` job zöld a teljes előzményen (`fetch-depth: 0`); helyben `gitleaks git --log-opts="--all"`: „no leaks found” | Nincs licencfüggés; a letöltés ellenőrzőösszeggel védett |
| 13 | 12-11 | CI | `cosign sign` egyszeri futtatása | **M** | Két egymást követő CI-futás bukott el a Sigstore átmeneti hibáján (`rekor.sigstore.dev … status 500`). Újrapróbálással a következő futások zöldek; `cosign-verify.txt` | Legfeljebb 4 kísérlet; a tagfrissítés az aláírás után van, így aláíratlan image nem került a devbe |
| 14 | 12-11 | Kiadás | A release a címkézett commit `sha-` image-ét lépteti elő | **M** | A csak dokumentációt érintő commithoz nem épül image (`paths-ignore`), így a címkézett commitnak nem feltétlenül van image-e. A próbakiadás (`v0.9.0`) a `values-dev.yaml`-ből olvasott taggel futott le | A release azt lépteti elő, ami a devben fut; az aláírását előtte ellenőrzi |
| 15 | 12-11 | GitOps | „Vészhelyzetben `argocd app rollback`” | **M** | `argocd-emergency-rollback.txt`: auto-sync mellett `rollback cannot be initiated when auto-sync is enabled`; kikapcsolva működik; visszakapcsolva az Argo a Git szerinti verziót állítja vissza | A runbook elsődleges útja a `git revert`; a history-rollback csak az auto-sync kikapcsolásával, ideiglenesen |
| 16 | 12-11 | Terheléses teszt | k6 a fejlesztői gépről, `kubectl port-forward`-on át (az AI saját első változata) | **X** | A dev elleni mérés p95 = 1004 ms. PromQL-lel ellenőrizve: az API-konténer CPU-ja 0,5 mag (a korlát), a fojtott időszeletek aránya 100%, a szerveroldali p95 megegyezik a kliensoldalival. Clusteren belüli k6: dev 25 kérés/s, prod 130 kérés/s, p95 150 ms | A k6 podból fut a Service ellen; a dev-eredmény kapacitás-megállapításként dokumentálva (`evidence/README.md`) – a tesztet nem lazítottuk, hogy átmenjen |
| 17 | 12-11 | Eszközök | Eszközök letöltése ellenőrzés nélkül (az AI saját első változata a helyi eszközöknél) | **M** | Egy megszakadt letöltés pontosan 16 MiB-os, csonka `trivy` binárist hagyott, amely szegmenshibával állt le; hasonló okból egy megszakított clusterépítés után a `kindnet` is 139-es kóddal lépett ki. Ellenőrzőösszeggel újra letöltve működik | Az Ansible-ben és a CI-ban minden letöltés SHA-256 ellenőrzéssel történik |
| 18 | 12-11 | Ansible | Playbook pinnelt verziókkal | **E** | `scripts/ansible-test.sh` tiszta Ubuntu 24.04 konténerben kétszer futtatja; a szkript maga bukik el, ha a 2. futás nem `changed=0` (`ansible-idempotency.txt`) | 2. futás: `ok=14 changed=0 failed=0`. Korlát: konténerben nincs systemd, a Docker szolgáltatás indítása ott kimarad (a kimenetben `skipped`) |
| 19 | 12-11 | Kiadás | A végső tag a `main` aktuális HEAD-jére (az AI lépése) | **M** | A `v0.9.0` próbakiadás lefutott, a `v1.0.0` tag pushára viszont nem indult release workflow. Ok: a HEAD a CI `[skip ci]` üzenetű tagfrissítő commitja volt, és a GitHub ilyen commitra a tag-eseményt is kihagyja (`gh run list --workflow release.yml`: nincs új futás). Megerősítés: a javító commit üzenetében is szerepelt a jelölés szövege, és a rá tett tag szintén nem indított futást; jelölés nélküli commiton a workflow lefutott | A kiadási tag mindig „rendes” commitra kerül; a szabály a README kiadási fejezetében szerepel |
| 20 | 12-11 | Kiadás | „A verziótag ugyanarra a digestre mutat, mint a devben futó image” (az AI állítása a release workflow-ban) | **M** | `docker buildx imagetools inspect --raw` mindkét tagre: a `v1.0.0` egy OCI index (`e1c63e…`), a `sha-17e2117` egy image-manifest (`db53e5…`); az index egyetlen bejegyzése viszont pontosan a `db53e5…` manifest (`release-v1.0.0.txt`) | Az image tartalma azonos, a tag digestje nem; a workflow szövege és a dokumentáció ehhez igazítva. Az index digestjét a release külön aláírja |
| 21 | 12-11 | Megfigyelhetőség | Hibaarány: `5xx kérések / összes kérés` (az AI recording rule-ja és dashboard-lekérdezése) | **M** | A Grafana-képernyőképen az elérhetőségi panelek „No data”-t mutattak. Ok: amíg nem volt 5xx válasz, a számlálónak nincs 5xx idősora, a hányados üres. Élő Prometheuson: régi kifejezés → üres, új (`… or <összes> * 0`) → `0`; a `cluster-state.txt`-ben a `orszem:http_error_ratio:rate1h` értéke mindkét környezetben 0 | Egészséges rendszeren az SLI 0 hibaarányt (100% elérhetőséget) mutat, nem hiányzó adatot; a riasztások ugyanerre a szabályra épülnek |
| 22 | 12-11 | Ellátási lánc | „A futtató image-ben csak a kész virtualenv van” (az AI megjegyzése a Dockerfile-ban) | **M** | A GitHub code scanning 6 nyitott Trivy-találatot mutatott, mind az alap-image-ben maradt `pip`-re (`code-scanning.txt`). A `pip` eltávolítása után helyben: `trivy image --ignore-unfixed` 0 találat, az alkalmazás importálható; a CI következő feltöltése 0 találat, mind a 6 riasztás `fixed` | A futtató image-ben nincs `pip`; a kapu (HIGH/CRITICAL) korábban is átment, de a MEDIUM találatok is megszűntek |
| 23 | 12-11 | CI | „Az előléptető PR-ek CI-futása azért piros, mert túl gyorsan olvasztottam be őket” (az AI magyarázata) | **X** | A `v1.0.1` előléptető PR-jénél (#4) kivártam a futást: `action_required` állapotban állt (a bot által nyitott PR futása jóváhagyásra vár), majd beolvasztáskor `failure` lett (`release-v1.0.0.txt` vége). A próba-PR (#3) csak azt igazolta, hogy felhasználói PR-re a pipeline lefut – a magyarázatot nem | A téves magyarázat javítva; a korlát és a lehetséges megoldás (App-token) dokumentálva. Tanulság: egy hihető ok nem bizonyíték, amíg nincs megfigyelve |

Összesen 23 bejegyzés: 4 elfogadott, 13 módosított, 6 elutasított javaslat.

## Amit ebből megtanultam

- **Az AI első változata többször volt hihető, mégis hibás** (4., 9., 16., 17. sor). Egyik
  sem derült volna ki olvasásból; mindet a futtatás fogta meg. A legtöbbet a „futtasd le,
  és nézd meg a kimenetet” szabály ért.
- **A terv sem volt hibátlan** (8., 11., 14. sor): a sorrendek (hook előbb, mint az
  adatbázis; push előbb, mint a szkennelés) papíron jól hangzottak.
- **A mérés fontosabb a küszöb teljesítésénél** (16. sor): a terheléses teszt elbukása a
  dev környezetben hasznosabb információ volt, mint egy átment teszt lett volna.
- Amit az AI nem tud helyettem: a képernyőképeket, a saját megértésemet, és annak
  eldöntését, hogy egy kompromisszum (pl. egy replikás adatbázis, hiányzó Loki) ebben a
  projektben elfogadható-e.
