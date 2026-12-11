# ADR-0002: Egy image, több belépési pont

**Állapot:** elfogadva

## Kontextus
A rendszer öt saját folyamatból áll (api, scheduler, worker, demo-target, webhook-sink),
amelyek ugyanazt a kódbázist és ugyanazokat a függőségeket használják. Minden image-et
szkennelni, SBOM-mal ellátni, aláírni és verziózni kell.

## Döntés
Egyetlen Docker-image készül; a komponensek csak az indítóparancsban különböznek
(`uvicorn orszem.api.main:app`, `python -m orszem.scheduler`, …).

A Dockerfile többlépcsős: a builder a `uv.lock` alapján készíti el a virtualenvet, a
futtató image-be csak ez kerül át. A folyamat nem root felhasználóként fut (uid 10001), a
fájlrendszer írásvédett, build-eszköz nincs a futtató image-ben.

## Következmények
- Egy szkennelés, egy SBOM, egy aláírás, egy verziócímke: az ellátási lánc egyszerű és
  ellenőrizhető; nem fordulhat elő, hogy a komponensek eltérő verzión futnak.
- A sémamigráció és a `wait-for-schema` initContainer is ugyanebből az image-ből fut, így
  a migrációs szkriptek verziója mindig egyezik az alkalmazáséval.
- Hátrány: a komponensek nem verziózhatók külön, és a demo-szolgáltatások kódja is benne
  van az éles image-ben (kis méret, külön belépési pont, alapból nem fut).

## Elvetett alternatívák
- **Komponensenként külön image:** ötszörös build-, szkennelési és aláírási munka, és
  verzióeltérési kockázat, miközben a tartalom 99%-ban azonos lenne.
