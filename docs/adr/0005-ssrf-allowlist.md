# ADR-0005: SSRF-védelem allowlisttel

**Állapot:** elfogadva

## Kontextus
A rendszer lényege, hogy a felhasználó által megadott URL-eket hív meg a saját
hálózatából – ez klasszikus SSRF-felület (Server-Side Request Forgery). Védelem nélkül
egy felhasználó a cluster belső szolgáltatásait vagy a felhő metaadat-végpontját
(`169.254.169.254`) is „monitorozhatná”, és a válaszkódokból, időzítésből információhoz
jutna. Ugyanez igaz a webhook-címekre.

## Döntés
A `domain/allowlist.py` `validate_target` függvénye dönt minden kimenő cím esetén:
1. csak `http` és `https` séma engedélyezett;
2. ha a host teljesen illeszkedik a `TARGET_ALLOWLIST` regexre, engedélyezett (így
   érhetők el a demo-szolgáltatások a belső hálózaton);
3. egyébként a hostnak – és minden címnek, amire feloldódik – publikusnak kell lennie:
   privát, loopback és link-local cím tiltott.

Az ellenőrzés **kétszer** fut: a monitor létrehozásakor/módosításakor (`400`), és minden
egyes kimenő hívás előtt a workerben. Az átirányításokat nem követjük, mert a `Location`
megkerülné az ellenőrzést.

## Következmények
- Alapértelmezetten (üres allowlist) csak publikus címek figyelhetők; a belső célokat
  környezetenként, tudatosan kell engedélyezni (Helm: a két demo-szolgáltatás neve).
- A regex teljes egyezést kér (`fullmatch`), így a `demo-target.evil.example` nem megy át.
- **Ismert korlát (DNS rebinding):** az ellenőrzés és a tényleges kapcsolódás között a
  név máshová oldódhat fel. A teljes védelemhez a feloldott IP-re kellene kapcsolódni
  (rögzített cím); ezt a hatókörön kívül hagytuk, a korlátot itt dokumentáljuk.
- Tesztek: `tests/unit/test_allowlist.py` (privát/loopback/metaadat cím, vegyes feloldás,
  részleges egyezés), `tests/integration/test_api.py` (400-as válaszok),
  `tests/integration/test_jobs_http.py` (a worker is elutasítja; átirányítást nem követ).

## Elvetett alternatívák
- **Nincs védelem:** elfogadhatatlan egy olyan szolgáltatásnál, amelynek a fő funkciója
  tetszőleges URL meghívása.
- **Csak tiltólista (privát tartományok):** a belső demo-célokat nem lehetne figyelni;
  a kettő kombinációja (alapból tiltás + explicit engedély) kell.
- **Hálózati szintű védelem (egress NetworkPolicy):** jó kiegészítő réteg lenne, de
  önmagában nem ad érthető hibaüzenetet a felhasználónak.
