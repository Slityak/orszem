# Runbook: végleg sikertelen webhook-kézbesítések (dead letter)

**Mikor:** az `OrszemWebhookDeadLettered` riasztás szól, vagy egy felhasználó jelzi, hogy
nem kapott értesítést egy incidensről.

**Kipróbálva:** [evidence/drill-webhook.txt](../evidence/drill-webhook.txt),
`make drill-webhook`; automatizált teszt: `test_flow_3_…` (e2e).

## Háttér

Egy kézbesítés `WEBHOOK_MAX_ATTEMPTS` sikertelen kísérlet után (exponenciális
visszalépéssel) `failed` állapotba kerül, és magától többet nem próbálkozik. Az adat nem
vész el: a sor a `webhook_deliveries` táblában marad a teljes payloaddal, és API-n át
újraküldhető.

## Lépések

1. **Mi akadt el, és miért?**

   ```bash
   curl -s -H "X-API-Key: $KEY" "$API/deliveries?status=failed" \
     | jq '.[] | {id, event, url, attempts, last_error, updated_at}'
   ```

   A `last_error` megmondja az okot: `HTTP 5xx` (a fogadó hibázik), `ConnectError` /
   `ConnectTimeout` (nem érhető el), `target not allowed` (a cím nincs az allowlistben –
   ez konfigurációs hiba, újraküldéssel nem javul).

2. **Állítsd helyre a fogadót** (vagy várd meg, amíg a gazdája megteszi). Amíg a fogadó
   hibázik, az újraküldés csak újabb dead lettert eredményez.

   Ha a webhook címe volt rossz: `PATCH /monitors/{id}` a helyes `webhook_url`-lel. A
   már létrejött kézbesítések a régi címre szólnak; azokat nem lehet átcímezni.

3. **Küldd újra:**

   ```bash
   curl -s -X POST -H "X-API-Key: $KEY" "$API/deliveries/<id>/retry" | jq '{id, status, attempts}'
   ```

   A kézbesítés `pending` lesz nulláról induló kísérletszámmal; a scheduler a következő
   körben felveszi. Nem `failed` kézbesítésre a válasz `409`.

   Mindet egyszerre:

   ```bash
   curl -s -H "X-API-Key: $KEY" "$API/deliveries?status=failed" | jq -r '.[].id' \
     | xargs -I{} curl -s -o /dev/null -w '{} %{http_code}\n' -X POST -H "X-API-Key: $KEY" "$API/deliveries/{}/retry"
   ```

4. **Ellenőrizd:**

   ```bash
   curl -s -H "X-API-Key: $KEY" "$API/deliveries?status=failed" | jq length     # 0
   ```

   A dashboard „Webhook-kézbesítések állapot szerint” paneljén a `succeeded` görbe
   megugrik.

## Megjegyzések

- A kézbesítés legalább egyszeri: újraküldésnél a fogadó elvben kétszer is megkaphatja
  ugyanazt az eseményt; az `incident_id` + `event` párral deduplikálhat.
- Egy régi `incident.opened` újraküldése azután is megérkezik, hogy az incidens lezárult;
  a payload az eredeti időbélyegeket tartalmazza.
