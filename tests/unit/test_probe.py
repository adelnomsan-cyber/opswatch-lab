"""Probe classification and timeout behaviour."""

from __future__ import annotations

import json
import socket
import ssl
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from opswatch.config import Target
from opswatch.probe import ERROR_CODES, classify_exception, probe


class Handler(BaseHTTPRequestHandler):
    mode = "ok"
    delay = 0.0

    def log_message(self, *args):
        return

    def do_GET(self):
        time.sleep(self.delay)
        if self.mode == "500":
            body = b"{}"
            self.send_response(500)
        elif self.mode == "404":
            body = b"{}"
            self.send_response(404)
        elif self.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://service-a:8080/health")
            body = b""
        elif self.mode == "bad":
            body = b"not-json"
            self.send_response(200)
        elif self.mode == "degraded":
            body = json.dumps({"status": "degraded"}).encode()
            self.send_response(200)
        else:
            body = json.dumps({"status": "ok", "service": "test"}).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def target_for(httpd) -> Target:
    port = httpd.server_address[1]
    return Target(id="service-a", service="service-a", url=f"http://127.0.0.1:{port}/health")


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("ok", None),
        ("500", "http_5xx"),
        ("404", "http_4xx"),
        ("bad", "bad_payload"),
        ("degraded", "bad_payload"),
        ("redirect", "redirect_blocked"),
    ],
)
def test_probe_classifies_responses(server, mode, expected):
    Handler.mode = mode
    Handler.delay = 0.0
    result = probe(target_for(server), timeout_seconds=3)
    Handler.mode = "ok"
    assert result.error_code == expected
    assert result.success is (expected is None)
    assert result.duration_ms >= 0


def test_probe_times_out(server):
    Handler.mode = "ok"
    Handler.delay = 1.0
    result = probe(target_for(server), timeout_seconds=0.2)
    Handler.delay = 0.0
    assert result.success is False
    assert result.error_code == "timeout"


def test_probe_reports_connection_refused():
    target = Target(id="service-a", service="service-a", url="http://127.0.0.1:1/health")
    result = probe(target, timeout_seconds=1)
    assert result.success is False
    assert result.error_code in {"conn_refused", "network_error"}


@pytest.mark.parametrize(
    "exc,code",
    [
        (TimeoutError(), "timeout"),
        (TimeoutError(), "timeout"),
        (ConnectionRefusedError(), "conn_refused"),
        (socket.gaierror("dns"), "dns_error"),
        (ssl.SSLError("bad"), "tls_error"),
        (urllib.error.URLError(TimeoutError()), "timeout"),
        (urllib.error.URLError(ConnectionRefusedError()), "conn_refused"),
        (urllib.error.URLError(socket.gaierror("dns")), "dns_error"),
        (urllib.error.URLError("unknown"), "network_error"),
        (ValueError("unexpected"), "network_error"),
    ],
)
def test_classify_exception(exc, code):
    assert classify_exception(exc) == code


def test_all_codes_are_bounded():
    assert classify_exception(urllib.error.HTTPError("u", 503, "s", {}, None)) == "http_5xx"
    assert classify_exception(urllib.error.HTTPError("u", 403, "s", {}, None)) == "http_4xx"
    assert classify_exception(urllib.error.HTTPError("u", 301, "s", {}, None)) == "redirect_blocked"
    assert {
        "timeout",
        "conn_refused",
        "dns_error",
        "tls_error",
        "http_5xx",
        "http_4xx",
        "redirect_blocked",
        "bad_payload",
        "network_error",
    } == ERROR_CODES
