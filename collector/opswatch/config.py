"""Configuration loading and validation for the OpsWatch collector.

Security note: the collector never accepts a target URL at runtime. Targets come
from a read-only YAML file that must reference the fixed allowlist of internal
service names. Anything else is rejected at startup (see docs/threat-model.md).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

# Fixed allowlist. Docker DNS names of the demo services on monitor_net.
ALLOWED_HOSTS: frozenset[str] = frozenset({"service-a", "service-b"})
ALLOWED_SCHEMES: frozenset[str] = frozenset({"http"})
ALLOWED_PORTS: frozenset[int] = frozenset({8080})
ALLOWED_PATH = "/health"
MAX_TARGETS = 8


class ConfigError(ValueError):
    """Raised when the target configuration fails validation."""


@dataclass(frozen=True)
class Target:
    id: str
    service: str
    url: str


@dataclass(frozen=True)
class Settings:
    interval_seconds: float
    probe_timeout_seconds: float
    open_after_failures: int
    resolve_after_successes: int
    retention_checks_days: int
    retention_incidents_days: int
    metrics_port: int
    database_path: Path
    max_workers: int


def _env_float(name: str, default: float, low: float, high: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {value}")
    return value


def _env_int(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}, got {value}")
    return value


def load_settings() -> Settings:
    return Settings(
        interval_seconds=_env_float("OPSWATCH_CHECK_INTERVAL_SECONDS", 15.0, 1.0, 3600.0),
        probe_timeout_seconds=_env_float("OPSWATCH_PROBE_TIMEOUT_SECONDS", 3.0, 0.1, 30.0),
        open_after_failures=_env_int("OPSWATCH_OPEN_AFTER_FAILURES", 3, 1, 20),
        resolve_after_successes=_env_int("OPSWATCH_RESOLVE_AFTER_SUCCESSES", 2, 1, 20),
        retention_checks_days=_env_int("OPSWATCH_RETENTION_CHECKS_DAYS", 7, 1, 365),
        retention_incidents_days=_env_int("OPSWATCH_RETENTION_INCIDENTS_DAYS", 30, 1, 3650),
        metrics_port=_env_int("OPSWATCH_METRICS_PORT", 9101, 1024, 65535),
        database_path=Path(os.environ.get("OPSWATCH_DB_PATH", "/data/opswatch.db")),
        max_workers=_env_int("OPSWATCH_MAX_WORKERS", 4, 1, 16),
    )


def validate_target_url(url: str) -> str:
    """Return the URL unchanged or raise ConfigError explaining why it is rejected."""
    if not isinstance(url, str) or not url.strip():
        raise ConfigError("target url must be a non-empty string")
    parts = urlsplit(url.strip())
    if parts.scheme not in ALLOWED_SCHEMES:
        raise ConfigError(f"scheme {parts.scheme!r} is not allowed (only http)")
    if parts.username or parts.password:
        raise ConfigError("credentials in target URLs are not allowed")
    if parts.hostname not in ALLOWED_HOSTS:
        raise ConfigError(f"host {parts.hostname!r} is not on the fixed allowlist ({', '.join(sorted(ALLOWED_HOSTS))})")
    try:
        port = parts.port
    except ValueError as exc:
        raise ConfigError("target url has an invalid port") from exc
    if port is not None and port not in ALLOWED_PORTS:
        raise ConfigError(f"port {port} is not allowed (only 8080)")
    if parts.path != ALLOWED_PATH:
        raise ConfigError(f"path {parts.path!r} is not allowed (only {ALLOWED_PATH})")
    if parts.query or parts.fragment:
        raise ConfigError("query strings and fragments are not allowed in target urls")
    return url.strip()


def parse_targets(document: Any) -> list[Target]:
    if not isinstance(document, dict) or "targets" not in document:
        raise ConfigError("targets file must be a mapping with a 'targets' key")
    raw_targets = document["targets"]
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ConfigError("'targets' must be a non-empty list")
    if len(raw_targets) > MAX_TARGETS:
        raise ConfigError(f"at most {MAX_TARGETS} targets are supported")

    targets: list[Target] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(raw_targets):
        if not isinstance(item, dict):
            raise ConfigError(f"target #{index} must be a mapping")
        extra = set(item) - {"id", "service", "url"}
        if extra:
            raise ConfigError(f"target #{index} has unsupported keys: {sorted(extra)}")
        for key in ("id", "service", "url"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ConfigError(f"target #{index} is missing '{key}'")
        target_id = item["id"].strip()
        service = item["service"].strip()
        if not target_id.replace("-", "").replace("_", "").isalnum():
            raise ConfigError(f"target id {target_id!r} must be alphanumeric with - or _")
        if service not in ALLOWED_HOSTS:
            raise ConfigError(f"target {target_id!r} uses unknown service {service!r}")
        if target_id in seen_ids:
            raise ConfigError(f"duplicate target id {target_id!r}")
        seen_ids.add(target_id)
        url = validate_target_url(item["url"])
        if urlsplit(url).hostname != service:
            raise ConfigError(f"target {target_id!r} url host does not match its service field")
        targets.append(Target(id=target_id, service=service, url=url))
    return targets


def load_targets(path: str | Path) -> list[Target]:
    target_path = Path(path)
    try:
        raw = target_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read targets file {target_path}: {exc}") from exc
    try:
        document = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError(f"targets file is not valid YAML: {exc}") from exc
    return parse_targets(document)
