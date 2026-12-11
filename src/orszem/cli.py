"""Parancssori segédeszköz: API-kulcsok létrehozása."""

import argparse
import hashlib
import secrets
import sys

from sqlalchemy.dialects.postgresql import insert

from orszem.core.config import get_settings
from orszem.core.db import session_scope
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orszem.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-api-key", help="új API-kulcs; egyszer írja ki")
    create.add_argument("--name", required=True)
    commands.add_parser("ensure-bootstrap-key", help="a BOOTSTRAP_API_KEY felvétele, ha hiányzik")
    args = parser.parse_args(argv)

    configure_logging("cli", get_settings().log_level)
    if args.command == "create-api-key":
        raw_key = create_api_key(args.name)
        # Ez a parancs egyetlen kimenete, és az egyetlen alkalom, amikor a kulcs látható;
        # szándékosan a stdout-ra megy, nem a naplóba.
        sys.stdout.write(raw_key + "\n")
    elif args.command == "ensure-bootstrap-key":
        log.info("bootstrap_key", ensured=ensure_bootstrap_key())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
