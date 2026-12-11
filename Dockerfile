# syntax=docker/dockerfile:1
# Egy image, több belépési pont (ADR-0002): api, scheduler, worker, demo-target, webhook-sink.

FROM ghcr.io/astral-sh/uv:0.13.13 AS uv

FROM python:3.12-slim-bookworm AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Előbb csak a függőségek (a lockfile-ból, reprodukálhatóan), hogy a réteg cache-elhető legyen.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# A futtató image-ben nincs uv, fordító vagy pip-cache: csak a kész virtualenv.
FROM python:3.12-slim-bookworm AS runtime
ARG VERSION=dev
ARG REVISION=unknown
ARG SOURCE=https://github.com/Slityak/orszem
LABEL org.opencontainers.image.title="orszem" \
      org.opencontainers.image.description="Őrszem – uptime-monitor és riasztó szolgáltatás" \
      org.opencontainers.image.source="${SOURCE}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"
# Az alap-image csak időnként épül újra; a közben megjelent Debian biztonsági frissítéseket
# itt vesszük fel, különben a Trivy-kapu javítható HIGH/CRITICAL hibákon bukna el
# (docs/evidence/trivy-before-base-upgrade.txt).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
# Az alkalmazás a builderből átmásolt virtualenvből fut, a pip-re futásidőben nincs szükség:
# eltávolítva kisebb a támadási felület, és megszűnnek a pip saját CVE-találatai
# (docs/evidence/code-scanning.txt).
RUN python -m pip uninstall --yes --root-user-action=ignore pip
RUN groupadd --gid 10001 orszem \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin orszem
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
EXPOSE 8000 9100
# Nincs HEALTHCHECK: a Compose healthcheck és a K8s probe-ok kezelik, komponensenként eltérően.
CMD ["uvicorn", "orszem.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
