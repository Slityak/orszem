from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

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
