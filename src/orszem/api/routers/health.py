"""Liveness, readiness és metrikák – azonosítás nélkül."""

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from orszem.core import db, queue
from orszem.core.logging import get_logger

router = APIRouter(tags=["ops"])
log = get_logger(__name__)


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness: szándékosan nem néz függőséget, különben egy DB-kiesés újraindítási
    hullámot okozna az API-podokon."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(response: Response) -> dict[str, str]:
    checks: dict[str, str] = {}
    for name, ping in (("database", db.ping_db), ("redis", queue.ping_redis)):
        try:
            ping()
            checks[name] = "ok"
        except Exception as exc:
            log.warning("readiness_check_failed", dependency=name, error=str(exc)[:200])
            checks[name] = "unavailable"
    if any(value != "ok" for value in checks.values()):
        response.status_code = 503
    return checks


@router.get("/metrics", include_in_schema=False)
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
