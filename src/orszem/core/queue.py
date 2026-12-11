"""Redis és RQ-sorok. A Redis csak szállítóközeg, az igazság forrása a DB (ADR-0003)."""

from functools import lru_cache

from redis import Redis
from rq import Queue

from orszem.core.config import get_settings

CHECKS_QUEUE = "checks"
WEBHOOKS_QUEUE = "webhooks"
QUEUE_NAMES = (CHECKS_QUEUE, WEBHOOKS_QUEUE)
JOB_TIMEOUT_SECONDS = 60


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_connect_timeout=3, socket_timeout=60)


def get_queue(name: str) -> Queue:
    return Queue(name, connection=get_redis(), default_timeout=JOB_TIMEOUT_SECONDS)


def ping_redis() -> None:
    get_redis().ping()


def reset_caches() -> None:
    get_redis.cache_clear()
