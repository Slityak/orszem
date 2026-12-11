"""Alembic környezet: az adatbázis-URL az alkalmazás beállításaiból jön."""

from alembic import context
from sqlalchemy import create_engine

from orszem.core.config import get_settings
from orszem.core.models import Base

target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline migráció nem támogatott; futó adatbázis kell")
run_migrations_online()
