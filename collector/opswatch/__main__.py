"""Collector entry point: load config, serve metrics, run probe cycles."""

from __future__ import annotations

import json
import logging
import os
import sys

from .cli import DEFAULT_TARGETS
from .config import ConfigError, load_settings, load_targets
from .engine import Collector, install_signal_handlers, serve_metrics
from .store import Store


def configure_logging() -> None:
    logging.basicConfig(
        level=os.environ.get("OPSWATCH_LOG_LEVEL", "INFO").upper(),
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def main() -> int:
    configure_logging()
    log = logging.getLogger("opswatch.collector")
    targets_path = os.environ.get("OPSWATCH_TARGETS_FILE", str(DEFAULT_TARGETS))
    try:
        settings = load_settings()
        targets = load_targets(targets_path)
    except ConfigError as exc:
        log.error(json.dumps({"event": "config_rejected", "error": str(exc)}))
        return 2

    store = Store(settings.database_path)
    collector = Collector(targets, settings, store)
    install_signal_handlers(collector)
    serve_metrics(settings.metrics_port)
    log.info(
        json.dumps(
            {
                "event": "collector_started",
                "targets": [target.id for target in targets],
                "interval_seconds": settings.interval_seconds,
                "probe_timeout_seconds": settings.probe_timeout_seconds,
                "open_after_failures": settings.open_after_failures,
                "resolve_after_successes": settings.resolve_after_successes,
                "database": str(settings.database_path),
                "metrics_port": settings.metrics_port,
            }
        )
    )
    collector.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
