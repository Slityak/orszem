# ADR-0001: Python 3.12, FastAPI, szinkron SQLAlchemy 2, Alembic, uv

**Állapot:** elfogadva

## Kontextus
Egy fő, néhány nap alatt készít el egy API-ból, ütemezőből és háttérfeldolgozóból álló
rendszert, amelyet jól kell tudni tesztelni, és amelynek a függőségei reprodukálhatóak.
A terhelés I/O-kötött (HTTP-hívások, adatbázis), a számítási igény elhanyagolható.

## Döntés
- **Python 3.12 + FastAPI:** a pydantic-sémákból validáció és OpenAPI-dokumentáció
  (`/docs`) is adódik, a `TestClient` miatt az API integrációs szinten olcsón tesztelhető.
- **SQLAlchemy 2, szinkron módban, psycopg 3-mal:** az ütemező kulcsművelete
  (`SELECT … FOR UPDATE SKIP LOCKED`) és a rövid tranzakciók szinkron kóddal egyszerűen
  és jól követhetően írhatók le. A FastAPI a szinkron handlereket szálkészletben futtatja,
  ami ennél a terhelésnél bőven elég (lásd a k6-mérést az evidence mappában).
- **Alembic:** verziózott, visszaléptethető sémamigráció; teszt ellenőrzi a fel-le utat.
- **uv + `uv.lock`:** a lockfile-ból a CI, a Docker-build és a fejlesztői gép ugyanazokat
  a csomagverziókat telepíti (`uv sync --frozen`).
- **Teljes type hint, `mypy --strict`, ruff:** a pre-commitban és a CI-ban is.

## Következmények
- Az async hiánya miatt egy API-folyamat párhuzamossága a szálkészlet méretéig terjed;
  skálázni replikákkal lehet (prodban 2 API-replika).
- A lockfile-t a függőségek változásakor frissíteni kell (`uv lock`).

## Elvetett alternatívák
- **Async SQLAlchemy:** nagyobb komplexitás (session-életciklus, tesztelés) érdemi haszon
  nélkül ennél a terhelésnél.
- **Node.js / TypeScript:** egyenértékű választás lett volna; a Python mellett a
  háttérfeldolgozó (RQ) és az adatréteg egyszerűsége szólt.
- **pip + requirements.txt:** nincs hash-ekkel rögzített, tranzitív függőségeket is
  tartalmazó lockfile külön eszköz nélkül.
