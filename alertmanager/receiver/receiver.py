"""Local webhook receiver for Alertmanager notifications.

Writes every notification to /data/notifications.jsonl and prints a one-line
summary to stdout, so the drill can show the alert without a mail server or any
outbound connection.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA_DIR = Path(os.environ.get("RECEIVER_DATA_DIR", "/data"))
PORT = int(os.environ.get("RECEIVER_PORT", "8085"))
MAX_BODY_BYTES = 256 * 1024
LOCK = threading.Lock()


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class Handler(BaseHTTPRequestHandler):
    server_version = "opswatch-receiver"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.split("?")[0] == "/health":
            self._send(200, {"status": "ok", "receiver": "alertmanager-webhook"})
            return
        self._send(404, {"status": "not_found"})

    def do_POST(self) -> None:
        if self.path.split("?")[0] != "/alerts":
            self._send(404, {"status": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send(400, {"status": "bad_length"})
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send(413, {"status": "body_size_rejected", "limit": MAX_BODY_BYTES})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send(400, {"status": "bad_json"})
            return

        alerts = payload.get("alerts", []) if isinstance(payload, dict) else []
        record = {
            "received_at": utcnow(),
            "status": payload.get("status") if isinstance(payload, dict) else None,
            "receiver": payload.get("receiver") if isinstance(payload, dict) else None,
            "alerts": [
                {
                    "status": alert.get("status"),
                    "alertname": alert.get("labels", {}).get("alertname"),
                    "service": alert.get("labels", {}).get("service"),
                    "severity": alert.get("labels", {}).get("severity"),
                    "startsAt": alert.get("startsAt"),
                    "endsAt": alert.get("endsAt"),
                    "summary": alert.get("annotations", {}).get("summary"),
                }
                for alert in alerts
                if isinstance(alert, dict)
            ],
        }
        with LOCK:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            with (DATA_DIR / "notifications.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record) + "\n")
        sys.stdout.write(json.dumps({"event": "notification_received", **record}) + "\n")
        sys.stdout.flush()
        self._send(200, {"status": "received", "alerts": len(record["alerts"])})


def main() -> int:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    sys.stdout.write(json.dumps({"event": "receiver_started", "port": PORT}) + "\n")
    sys.stdout.flush()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
