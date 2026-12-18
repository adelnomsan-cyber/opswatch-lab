"""Single HTTP probe with bounded error classification.

Only the fixed allowlisted targets from config.py ever reach this module. The
probe follows no redirects, reads at most MAX_BODY_BYTES and always returns
within the configured timeout.
"""

from __future__ import annotations

import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from .config import Target

USER_AGENT = "opswatch-collector/0.1.0"
MAX_BODY_BYTES = 8192

# Bounded, fixed set of error codes stored in check_results.error_code.
ERROR_CODES: frozenset[str] = frozenset(
    {
        "timeout",
        "conn_refused",
        "dns_error",
        "tls_error",
        "http_5xx",
        "http_4xx",
        "redirect_blocked",
        "bad_payload",
        "network_error",
    }
)


@dataclass(frozen=True)
class ProbeResult:
    target_id: str
    success: bool
    duration_ms: float
    error_code: str | None = None
    http_status: int | None = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: a redirect is a probe failure, not a new destination."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def classify_exception(exc: BaseException) -> str:
    """Map an exception to one of the bounded error codes."""
    if isinstance(exc, urllib.error.HTTPError):
        if 500 <= exc.code <= 599:
            return "http_5xx"
        if 400 <= exc.code <= 499:
            return "http_4xx"
        if 300 <= exc.code <= 399:
            return "redirect_blocked"
        return "network_error"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(exc, socket.gaierror):
        return "dns_error"
    if isinstance(exc, ssl.SSLError):
        return "tls_error"
    if isinstance(exc, ConnectionRefusedError):
        return "conn_refused"
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            return "timeout"
        if isinstance(reason, socket.gaierror):
            return "dns_error"
        if isinstance(reason, ssl.SSLError):
            return "tls_error"
        if isinstance(reason, ConnectionRefusedError):
            return "conn_refused"
        return "network_error"
    if isinstance(exc, ConnectionError):
        return "conn_refused"
    return "network_error"


def probe(target: Target, timeout_seconds: float) -> ProbeResult:
    started = time.monotonic()
    request = urllib.request.Request(
        target.url,
        method="GET",
        headers={
            "User-Agent": USER_AGENT,
            "Connection": "close",
            "Accept": "application/json",
        },
    )
    try:
        with _OPENER.open(request, timeout=timeout_seconds) as response:
            status = response.getcode()
            body = response.read(MAX_BODY_BYTES)
        duration_ms = round((time.monotonic() - started) * 1000.0, 2)
        if status != 200:
            code = "http_5xx" if status >= 500 else "http_4xx"
            return ProbeResult(target.id, False, duration_ms, code, status)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return ProbeResult(target.id, False, duration_ms, "bad_payload", status)
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            return ProbeResult(target.id, False, duration_ms, "bad_payload", status)
        return ProbeResult(target.id, True, duration_ms, None, status)
    except BaseException as exc:  # noqa: BLE001 - classified below, never re-raised
        duration_ms = round((time.monotonic() - started) * 1000.0, 2)
        code = classify_exception(exc)
        assert code in ERROR_CODES, code
        return ProbeResult(target.id, False, duration_ms, code, None)
