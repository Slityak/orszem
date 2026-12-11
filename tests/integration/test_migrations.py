from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from orszem import cli
from orszem.core import db
from orszem.core.models import Base
from tests.integration.conftest import alembic_config

EXPECTED = {"api_keys", "monitors", "check_results", "incidents", "webhook_deliveries"}


def table_names() -> set[str]:
    return set(inspect(db.get_engine()).get_table_names())


def test_migration_down_and_up_again() -> None:
    assert table_names() >= EXPECTED
    command.downgrade(alembic_config(), "base")
    assert not (table_names() & EXPECTED)
    command.upgrade(alembic_config(), "head")
    assert table_names() >= EXPECTED


def test_models_match_migrated_schema() -> None:
    """Ha valaki a modellt módosítja migráció nélkül, ez a teszt megfogja."""
    with db.get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_wait_for_schema_tracks_migration_state() -> None:
    """A podok initContainere ezzel várja meg a migrációs Jobot."""
    assert cli.schema_is_current() is True
    assert cli.main(["wait-for-schema", "--timeout", "1"]) == 0
    command.downgrade(alembic_config(), "base")
    try:
        assert cli.schema_is_current() is False
        assert cli.wait_for_schema(timeout=0.2, interval=0.1) is False
        assert cli.main(["wait-for-schema", "--timeout", "0.1"]) == 1
    finally:
        command.upgrade(alembic_config(), "head")
