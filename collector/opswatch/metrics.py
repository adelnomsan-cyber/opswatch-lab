"""Prometheus metrics for the collector.

Label values are always drawn from the fixed target configuration (service ids
from the allowlist), never from HTTP responses or user input.
"""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

REGISTRY = CollectorRegistry(auto_describe=True)

TARGET_UP = Gauge(
    "opswatch_target_up",
    "Result of the last probe for a target: 1 success, 0 failure.",
    ["service"],
    registry=REGISTRY,
)
PROBE_DURATION = Histogram(
    "opswatch_probe_duration_seconds",
    "Probe duration in seconds.",
    ["service"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 3.0),
    registry=REGISTRY,
)
CHECKS_TOTAL = Counter(
    "opswatch_checks_total",
    "Completed probes by fixed result label. Resets when the collector restarts.",
    ["service", "result"],
    registry=REGISTRY,
)
INCIDENT_OPEN = Gauge(
    "opswatch_incident_open",
    "1 while an incident is open for the target, 0 otherwise.",
    ["service"],
    registry=REGISTRY,
)
CONSECUTIVE_FAILURES = Gauge(
    "opswatch_consecutive_failures",
    "Consecutive failed probes for the target.",
    ["service"],
    registry=REGISTRY,
)
LAST_CHECK_TIMESTAMP = Gauge(
    "opswatch_last_check_timestamp_seconds",
    "Unix timestamp of the last completed probe for the target.",
    ["service"],
    registry=REGISTRY,
)
CYCLE_DURATION = Gauge(
    "opswatch_cycle_duration_seconds",
    "Duration of the most recent full probe cycle.",
    registry=REGISTRY,
)
CYCLE_OVERRUNS = Counter(
    "opswatch_cycle_overruns_total",
    "Cycles that took longer than the configured interval.",
    registry=REGISTRY,
)
COLLECTOR_INFO = Gauge(
    "opswatch_collector_info",
    "Collector build information; the value is always 1.",
    ["version"],
    registry=REGISTRY,
)
