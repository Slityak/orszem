"""FastAPI-függőségek: DB-session és API-kulcsos azonosítás."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from orszem.cli import hash_key
from orszem.core.db import get_sessionmaker
from orszem.core.models import ApiKey


def get_session() -> Iterator[Session]:
    """A handler maga commitol; itt csak a lezárás (és hiba esetén a rollback) történik."""
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(get_session)]


def require_api_key(
    session: SessionDep, x_api_key: Annotated[str | None, Header()] = None
) -> ApiKey:
    if x_api_key:
        api_key = session.execute(
            select(ApiKey).where(ApiKey.key_hash == hash_key(x_api_key))
        ).scalar_one_or_none()
        if api_key is not None:
            return api_key
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED, detail="missing or invalid API key"
    )


ApiKeyDep = Annotated[ApiKey, Depends(require_api_key)]
