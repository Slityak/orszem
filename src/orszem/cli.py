"""Parancssori segédeszköz: API-kulcsok létrehozása."""

import argparse
import hashlib
import secrets
import sys
import time

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.dialects.postgresql import insert

from orszem.core.config import get_settings
from orszem.core.db import get_engine, session_scope
from orszem.core.logging import configure_logging, get_logger
from orszem.core.models import ApiKey

log = get_logger(__name__)


def hash_key(raw_key: str) -> str:
    """Az API-kulcs nagy entrópiájú véletlen érték, ezért sózatlan SHA-256 elég: nincs
    szótár, amit elő lehetne számolni, a keresés pedig egyetlen indexelt lekérdezés."""
    return hashlib.sha256(raw_key.encode()).hexdigest()


def create_api_key(name: str) -> str:
    raw_key = secrets.token_urlsafe(32)
    with session_scope() as session:
        session.add(ApiKey(name=name, key_hash=hash_key(raw_key)))
    return raw_key


def ensure_bootstrap_key() -> bool:
    """A BOOTSTRAP_API_KEY környezeti változó kulcsát idempotensen felveszi (hash-elve)."""
    raw_key = get_settings().bootstrap_api_key
    if not raw_key:
        return False
    with session_scope() as session:
        session.execute(
            insert(ApiKey)
            .values(name="bootstrap", key_hash=hash_key(raw_key))
            .on_conflict_do_nothing(index_elements=[ApiKey.key_hash])
        )
    return True


def schema_is_current(alembic_ini: str = "alembic.ini") -> bool:
    """Igaz, ha a DB az image-ben lévő legfrissebb migrációs verzión áll."""
    head = ScriptDirectory.from_config(Config(alembic_ini)).get_current_head()
    with get_engine().connect() as conn:
        return MigrationContext.configure(conn).get_current_revision() == head


def wait_for_schema(timeout: float, interval: float = 2.0) -> bool:
    """A podok initContainere hívja: megvárja, hogy a migrációs Job lefusson."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            if schema_is_current():
                return True
            log.info("schema_not_ready", reason="migration pending")
        except Exception as exc:
            # Induláskor természetes, hogy a DB még nem érhető el; naplózzuk és várunk.
            log.info("schema_not_ready", reason=str(exc)[:200])
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orszem.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-api-key", help="új API-kulcs; egyszer írja ki")
    create.add_argument("--name", required=True)
    commands.add_parser("ensure-bootstrap-key", help="a BOOTSTRAP_API_KEY felvétele, ha hiányzik")
    wait = commands.add_parser("wait-for-schema", help="megvárja a migrációk lefutását")
    wait.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args(argv)

    configure_logging("cli", get_settings().log_level)
    if args.command == "create-api-key":
        raw_key = create_api_key(args.name)
        # Ez a parancs egyetlen kimenete, és az egyetlen alkalom, amikor a kulcs látható;
        # szándékosan a stdout-ra megy, nem a naplóba.
        sys.stdout.write(raw_key + "\n")
    elif args.command == "ensure-bootstrap-key":
        log.info("bootstrap_key", ensured=ensure_bootstrap_key())
    elif args.command == "wait-for-schema" and not wait_for_schema(args.timeout):
        log.error("schema_wait_timeout", timeout=args.timeout)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
