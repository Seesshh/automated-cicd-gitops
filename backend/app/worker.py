"""Background worker process (`python -m app.worker`).

Used in Docker Compose and Kubernetes, where the API runs with
RUN_BACKGROUND_JOBS=false so that polling happens exactly once. Serves a tiny
health endpoint on WORKER_HEALTH_PORT for the liveness probe.
"""

from __future__ import annotations

import logging
import os
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app.background import start_scheduler
from app.config import get_settings
from app.logging_setup import configure_logging

log = logging.getLogger("app.worker")


class _Health(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        ok = self.path == "/healthz"
        self.send_response(200 if ok else 404)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}' if ok else b"{}")

    def log_message(self, *_args) -> None:  # keep probe noise out of the logs
        return


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    scheduler = start_scheduler(settings)
    log.info("worker started with jobs: %s", ", ".join(scheduler.jobs) or "none")

    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("WORKER_HEALTH_PORT", "8001"))), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    stop.wait()
    log.info("worker stopping")
    server.shutdown()
    scheduler.stop()


if __name__ == "__main__":
    main()
