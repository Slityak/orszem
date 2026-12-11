"""RQ-worker: az ellenőrzéseket és a webhook-kézbesítéseket hajtja végre."""

from typing import Any

from rq import SimpleWorker

from orszem.core.config import get_settings
from orszem.core.logging import configure_logging, get_logger
from orszem.core.ops_server import Heartbeat, start_ops_server
from orszem.core.queue import QUEUE_NAMES, get_queue, get_redis

log = get_logger(__name__)

# Az RQ tétlenül `worker_ttl - 15` másodpercig blokkol a soron, és csak utána ad életjelet;
# az alapérték (420 s) mellett a liveness probe tétlen workert beragadtnak látna és
# újraindítaná. 30 s-os TTL-lel legalább 15 másodpercenként van életjel.
WORKER_TTL_SECONDS = 30


class OrszemWorker(SimpleWorker):
    """SimpleWorker: a feladat a worker folyamatában fut, nem forkolt gyerekben.

    Az alap RQ Worker minden feladathoz forkol; a gyerekben növelt Prometheus-számlálók
    a gyerekkel együtt elvesznének, a /metrics pedig mindig 0-t mutatna. A feladataink
    rövidek és I/O-kötöttek, a fork izolációjára nincs szükség; a párhuzamosságot
    replikákkal adjuk.
    """

    ops_heartbeat: Heartbeat | None = None

    def heartbeat(self, *args: Any, **kwargs: Any) -> None:
        super().heartbeat(*args, **kwargs)
        if self.ops_heartbeat is not None:
            self.ops_heartbeat.beat()


def main() -> None:
    settings = get_settings()
    configure_logging("worker", settings.log_level)
    heartbeat = Heartbeat(settings.heartbeat_max_age_seconds)
    start_ops_server(settings.ops_port, heartbeat)
    worker = OrszemWorker(
        [get_queue(name) for name in QUEUE_NAMES],
        connection=get_redis(),
        worker_ttl=WORKER_TTL_SECONDS,
    )
    worker.ops_heartbeat = heartbeat
    log.info("worker_started", queues=list(QUEUE_NAMES))
    worker.work(with_scheduler=False, logging_level=settings.log_level)


if __name__ == "__main__":
    main()
