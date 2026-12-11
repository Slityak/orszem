# ADR-0003: Redis + RQ, DB-vezérelt ütemezéssel és újrapróbálással

**Állapot:** elfogadva

## Kontextus
Az ellenőrzéseket időzítve, az API-tól függetlenül kell végrehajtani, a webhookokat pedig
újra kell próbálni. A feldolgozás nem veszíthet el munkát akkor sem, ha egy worker vagy a
sor összeomlik, és több ütemező-példány sem ütemezhet duplán.

## Döntés
- **A PostgreSQL az igazság forrása, a Redis csak szállítóközeg.** Az, hogy mi esedékes,
  a DB-ben van (`monitors.next_check_at`, `webhook_deliveries.next_attempt_at`).
- A scheduler `SELECT … FOR UPDATE SKIP LOCKED` lekérdezéssel választ, és ugyanabban a
  tranzakcióban előre tolja az esedékességet („lease”), majd a commit után RQ-feladatként
  sorba tesz.
- **A webhook-újrapróbálás nem RQ-retry, hanem DB-sor** (outbox-minta): a kísérletszám, a
  következő időpont és a végállapot (`failed` = dead letter) lekérdezhető és API-n át
  újraindítható.
- **A worker `SimpleWorker`:** a feladat a worker folyamatában fut, nem forkolt gyerekben.

## Következmények
- A Redis perzisztencia nélkül futhat: ha a sor tartalma elvész, a lease lejártakor a
  scheduler újra sorba teszi a munkát. A legrosszabb eset egy intervallumnyi késés.
  Bizonyíték: `tests/integration/test_scheduler.py`, worker-kiesés gyakorlat.
- A webhook-kézbesítés legalább egyszeri (at-least-once); a fogadó az `incident_id` +
  `event` párral deduplikálhat.
- A dead letter nem egy külön sorban „eltűnő” üzenet, hanem látható adat
  (`GET /deliveries?status=failed`), ami üzemeltetési szempontból sokat ér.

### Miért SimpleWorker?
Az alap RQ `Worker` minden feladathoz forkol. A gyerekfolyamatban növelt
Prometheus-számlálók a gyerekkel együtt megszűnnek, így a `/metrics` mindig nullát mutatna.
A feladatok rövidek és I/O-kötöttek, a fork izolációjára nincs szükség; a párhuzamosságot
replikákkal adjuk. Ehhez a workernek saját ops-végpontja van (`core/ops_server.py`), amely
a fő ciklus „szívverését” is figyeli; az RQ életjel-időközét ezért 15 másodpercre vettük
(alapból ~7 perc lenne, amit a liveness probe beragadásnak látna – regressziós teszt:
`test_idle_worker_heartbeats_well_within_liveness_window`).

## Elvetett alternatívák
- **RQ beépített retry + rq-scheduler:** az újrapróbálás állapota a Redisben lenne, ami
  perzisztencia nélkül elveszhet, és API-ból nehezen kérdezhető le.
- **Celery:** többet tud (beat, chord, sokféle broker), de ennyi feladattípushoz
  indokolatlan konfigurációs és üzemeltetési teher.
- **RabbitMQ, Kafka:** tartós, particionált üzenetkezelés; egy fős, két feladattípusú
  rendszerhez túlméretezett, és a „mi esedékes” kérdést akkor is a DB-nek kellene
  megválaszolnia.
- **Csak DB, sor nélkül (a worker közvetlenül a DB-ből húz):** működne, de a sor
  szétválasztja az ütemezést és a végrehajtást, és a sorhossz jó telítettségi metrika.
