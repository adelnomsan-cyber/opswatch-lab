"""Probe scheduling, incident transitions and metric publication."""

from __future__ import annotations

import json
import logging
import signal
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from prometheus_client import start_http_server

from . import metrics
from .config import Settings, Target
from .probe import ProbeResult
from .probe import probe as default_probe
from .store import Store, isoformat

LOGGER = logging.getLogger("opswatch.collector")

ProbeFn = Callable[[Target, float], ProbeResult]


class Collector:
    """Runs non-overlapping probe cycles against the allowlisted targets."""

    def __init__(
        self,
        targets: list[Target],
        settings: Settings,
        store: Store,
        probe_fn: ProbeFn = default_probe,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.targets = targets
        self.settings = settings
        self.store = store
        self.probe_fn = probe_fn
        self.clock = clock
        self.sleeper = sleeper
        self._stop = threading.Event()
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, min(settings.max_workers, len(targets))),
            thread_name_prefix="probe",
        )
        self.cycles = 0
        self._last_prune = 0.0
        for target in targets:
            metrics.COLLECTOR_INFO.labels(version="0.1.0").set(1)
            if store.target_state(target.id) is None:
                store.reconstruct_state([target.id], settings.open_after_failures)
            self._publish_state(target)

    # ------------------------------------------------------------------ cycle
    def run_cycle(self) -> dict:
        started = self.clock()
        futures = {
            self._executor.submit(self.probe_fn, target, self.settings.probe_timeout_seconds): target
            for target in self.targets
        }
        results: list[ProbeResult] = []
        deadline = self.settings.probe_timeout_seconds + 2.0
        for future, target in futures.items():
            try:
                results.append(future.result(timeout=deadline))
            except Exception as exc:  # noqa: BLE001 - a stuck probe is a failed probe
                LOGGER.warning(
                    json.dumps(
                        {
                            "event": "probe_worker_failed",
                            "target_id": target.id,
                            "error": type(exc).__name__,
                        }
                    )
                )
                results.append(
                    ProbeResult(
                        target.id,
                        False,
                        round(deadline * 1000, 2),
                        "network_error",
                        None,
                    )
                )

        checked_at = datetime.now(timezone.utc)
        transitions = self.store.record_cycle(
            results,
            open_after_failures=self.settings.open_after_failures,
            resolve_after_successes=self.settings.resolve_after_successes,
            checked_at=checked_at,
        )
        for result in results:
            service = self._service_for(result.target_id)
            metrics.TARGET_UP.labels(service=service).set(1 if result.success else 0)
            metrics.PROBE_DURATION.labels(service=service).observe(result.duration_ms / 1000.0)
            metrics.CHECKS_TOTAL.labels(service=service, result="success" if result.success else "failure").inc()
            metrics.LAST_CHECK_TIMESTAMP.labels(service=service).set(checked_at.timestamp())

        for target in self.targets:
            self._publish_state(target)

        elapsed = self.clock() - started
        metrics.CYCLE_DURATION.set(elapsed)
        self.cycles += 1
        summary = {
            "event": "cycle_complete",
            "cycle": self.cycles,
            "duration_ms": round(elapsed * 1000.0, 2),
            "checked_at": isoformat(checked_at),
            "targets": {
                result.target_id: {
                    "success": result.success,
                    "duration_ms": result.duration_ms,
                    "error_code": result.error_code,
                    "consecutive_failures": transitions[result.target_id]["failures"],
                    "consecutive_successes": transitions[result.target_id]["successes"],
                    "incident_opened": transitions[result.target_id]["opened"],
                    "incident_resolved": transitions[result.target_id]["resolved"],
                }
                for result in results
            },
        }
        LOGGER.info(json.dumps(summary))
        self._maybe_prune()
        return summary

    def _publish_state(self, target: Target) -> None:
        state = self.store.target_state(target.id)
        if state is None:
            return
        open_incident = any(incident["target_id"] == target.id for incident in self.store.open_incidents())
        metrics.INCIDENT_OPEN.labels(service=target.service).set(1 if open_incident else 0)
        metrics.CONSECUTIVE_FAILURES.labels(service=target.service).set(state["consecutive_failures"])

    def _service_for(self, target_id: str) -> str:
        for target in self.targets:
            if target.id == target_id:
                return target.service
        return "unknown"

    def _maybe_prune(self) -> None:
        now = time.monotonic()
        if now - self._last_prune < 3600:
            return
        self._last_prune = now
        deleted = self.store.prune(self.settings.retention_checks_days, self.settings.retention_incidents_days)
        LOGGER.info(json.dumps({"event": "retention_prune", **deleted}))

    # ------------------------------------------------------------- lifecycle
    def run_forever(self) -> None:
        while not self._stop.is_set():
            started = self.clock()
            try:
                self.run_cycle()
            except Exception:
                LOGGER.exception(json.dumps({"event": "cycle_failed"}))
            elapsed = self.clock() - started
            remaining = self.settings.interval_seconds - elapsed
            if remaining < 0:
                metrics.CYCLE_OVERRUNS.inc()
                LOGGER.warning(
                    json.dumps(
                        {
                            "event": "cycle_overrun",
                            "elapsed_ms": round(elapsed * 1000.0, 2),
                            "interval_ms": round(self.settings.interval_seconds * 1000.0, 2),
                        }
                    )
                )
                remaining = 0.0
            if self._stop.wait(remaining):
                break
        self.shutdown()

    def request_stop(self, *_args) -> None:
        LOGGER.info(json.dumps({"event": "shutdown_requested"}))
        self._stop.set()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True)
        self.store.close()
        LOGGER.info(json.dumps({"event": "collector_stopped", "cycles": self.cycles}))


def serve_metrics(port: int) -> None:
    start_http_server(port, registry=metrics.REGISTRY)
    LOGGER.info(json.dumps({"event": "metrics_server_started", "port": port}))


def install_signal_handlers(collector: Collector) -> None:
    signal.signal(signal.SIGTERM, collector.request_stop)
    signal.signal(signal.SIGINT, collector.request_stop)
