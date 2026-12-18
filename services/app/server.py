"""Minimal demo HTTP service used as a monitored target.

It has no outbound dependencies, no user input that changes behaviour and no
filesystem writes, so it can run read-only as a non-root user.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVICE_NAME = os.environ.get("SERVICE_NAME", "service-a")
PORT = int(os.environ.get("PORT", "8080"))
VERSION = "0.1.0"
STARTED_AT = time.time()
REQUEST_COUNT = 0
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "opswatch-demo"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        # Log only method, path and status: no headers, no client addresses.
        sys.stdout.write(
            json.dumps(
                {
                    "event": "request",
                    "service": SERVICE_NAME,
                    "method": self.command,
                    "path": self.path.split("?")[0],
                    "status": getattr(self, "_status", None),
                }
            )
            + "\n"
        )
        sys.stdout.flush()

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._status = status
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        global REQUEST_COUNT
        path = self.path.split("?")[0]
        with LOCK:
            REQUEST_COUNT += 1
        if path == "/health":
            self._send(
                200,
                {
                    "status": "ok",
                    "service": SERVICE_NAME,
                    "version": VERSION,
                    "uptime_seconds": round(time.time() - STARTED_AT, 3),
                },
            )
        elif path == "/":
            self._send(
                200,
                {
                    "service": SERVICE_NAME,
                    "version": VERSION,
                    "requests": REQUEST_COUNT,
                    "endpoints": ["/", "/health"],
                },
            )
        else:
            self._send(404, {"status": "not_found", "service": SERVICE_NAME})

    def do_HEAD(self) -> None:
        self._send(405, {"status": "method_not_allowed"})

    def do_POST(self) -> None:
        self._send(405, {"status": "method_not_allowed"})


def main() -> int:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True

    def stop(*_args) -> None:
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    sys.stdout.write(json.dumps({"event": "service_started", "service": SERVICE_NAME, "port": PORT}) + "\n")
    sys.stdout.flush()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
        sys.stdout.write(json.dumps({"event": "service_stopped", "service": SERVICE_NAME}) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
