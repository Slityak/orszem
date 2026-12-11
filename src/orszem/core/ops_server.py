"""Üzemeltetési HTTP-végpontok a workernek és a schedulernek.

A prometheus_client `start_http_server`-e csak /metrics-et ad. A K8s liveness
probe-hoz viszont tudnunk kell, hogy a fő ciklus él-e, ezért egy apró saját
szerver szolgálja ki a /metrics, /healthz és /readyz útvonalat; a /healthz a fő
ciklus utolsó "szívverésének" korát nézi.
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from prometheus_client import CONTENT_TYPE_LATEST, generate_latest


class Heartbeat:
    def __init__(self, max_age_seconds: float) -> None:
        self._max_age = max_age_seconds
        self._last = time.monotonic()

    def beat(self) -> None:
        self._last = time.monotonic()

    def alive(self) -> bool:
        return (time.monotonic() - self._last) <= self._max_age


def _make_handler(heartbeat: Heartbeat) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/metrics":
                self._send(200, generate_latest(), CONTENT_TYPE_LATEST)
            elif self.path in ("/healthz", "/readyz"):
                ok = heartbeat.alive()
                body = b'{"status":"ok"}' if ok else b'{"status":"stalled"}'
                self._send(200 if ok else 503, body, "application/json")
            else:
                self._send(404, b'{"detail":"Not Found"}', "application/json")

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            """A probe-ok naplózása csak zaj lenne."""

    return Handler


def start_ops_server(port: int, heartbeat: Heartbeat) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("0.0.0.0", port), _make_handler(heartbeat))
    threading.Thread(target=server.serve_forever, name="ops-server", daemon=True).start()
    return server
