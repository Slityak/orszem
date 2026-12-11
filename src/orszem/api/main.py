"""Az Őrszem REST API belépési pontja."""

import re
import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from orszem.api.routers import health, incidents, monitors
from orszem.core import metrics
from orszem.core.config import get_settings
from orszem.core.logging import configure_logging, get_logger

log = get_logger(__name__)
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_QUIET_ROUTES = frozenset({"/healthz", "/readyz", "/metrics"})


def _route_template(request: Request) -> str:
    """A metrika labelje az útvonal-sablon (pl. /monitors/{monitor_id}), nem a nyers path:
    a nyers path minden azonosítóra új idősort nyitna (kardinalitás-robbanás), az ismeretlen
    útvonalak pedig tetszőleges számú labelt gyárthatnának."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging("api", settings.log_level)
    app = FastAPI(
        title="Őrszem",
        version="1.0.0",
        description="Uptime-monitor és riasztó szolgáltatás. Azonosítás: `X-API-Key` header.",
    )

    @app.middleware("http")
    async def observe(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # Nem nyeljük el: kontextussal naplózzuk, a kliens konzisztens JSON-t kap.
            log.exception("unhandled_error", method=request.method, path=request.url.path)
            response = JSONResponse({"detail": "internal server error"}, status_code=500)
        duration = time.perf_counter() - started
        route = _route_template(request)
        metrics.HTTP_REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        metrics.HTTP_DURATION.labels(request.method, route).observe(duration)
        response.headers["X-Request-ID"] = request_id
        if route not in _QUIET_ROUTES:
            log.info(
                "http_request",
                method=request.method,
                route=route,
                status=response.status_code,
                duration_ms=round(duration * 1000, 2),
            )
        return response

    app.include_router(health.router)
    app.include_router(monitors.router)
    app.include_router(incidents.router)
    return app


app = create_app()
