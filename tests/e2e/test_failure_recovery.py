"""End-to-end failure and recovery drill without containers.

Runs the real demo service handler and the real collector engine in one process
group: stop service A, watch the incident open at three failures, restart it,
watch it resolve after two successes, and confirm service B was untouched.
"""

from __future__ import annotations

import importlib.util
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from opswatch.config import Settings, Target
from opswatch.engine import Collector
from opswatch.probe import probe
from opswatch.store import Store

REPO_ROOT = Path(__file__).resolve().parents[2]


def load_demo_service():
    spec = importlib.util.spec_from_file_location("opswatch_demo_service", REPO_ROOT / "services" / "app" / "server.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class DemoService:
    def __init__(self, name: str) -> None:
        module = load_demo_service()
        module.SERVICE_NAME = name
        self.handler_class = module.Handler
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.handler_class)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def start(self) -> None:
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.thread.join(timeout=5)
        self.httpd.server_close()

    def restart(self) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), self.handler_class)
        self.httpd.daemon_threads = True
        self.start()


def test_outage_and_recovery_cycle(tmp_path):
    service_a = DemoService("service-a")
    service_b = DemoService("service-b")
    service_a.start()
    service_b.start()
    try:
        targets = [
            Target("service-a", "service-a", f"http://127.0.0.1:{service_a.port}/health"),
            Target("service-b", "service-b", f"http://127.0.0.1:{service_b.port}/health"),
        ]
        settings = Settings(
            interval_seconds=0.2,
            probe_timeout_seconds=1.0,
            open_after_failures=3,
            resolve_after_successes=2,
            retention_checks_days=7,
            retention_incidents_days=30,
            metrics_port=19101,
            database_path=tmp_path / "opswatch.db",
            max_workers=2,
        )
        store = Store(settings.database_path)
        collector = Collector(targets, settings, store, probe_fn=probe)

        # Healthy baseline: both targets up, no incidents.
        for _ in range(2):
            collector.run_cycle()
        assert [row["target_id"] for row in store.open_incidents()] == []

        # Stop service A and let the collector observe three failures.
        service_a.stop()
        time.sleep(0.1)
        collector.run_cycle()
        collector.run_cycle()
        assert store.open_incidents() == [], "two failures must not open an incident"
        collector.run_cycle()
        incidents = store.open_incidents()
        assert len(incidents) == 1
        assert incidents[0]["target_id"] == "service-a"
        assert incidents[0]["failure_count"] == 3
        assert incidents[0]["error_code"] in {
            "conn_refused",
            "network_error",
            "timeout",
        }

        # Service B keeps reporting healthy while A is down.
        state_b = store.target_state("service-b")
        assert state_b["last_result"] == "success"
        assert store.availability("service-b", 3600, 0.2)["availability"] == 1.0

        # One more failure must not open a second incident.
        collector.run_cycle()
        assert len(store.open_incidents()) == 1

        # Restart service A: one success is not enough, the second resolves it.
        service_a.restart()
        time.sleep(0.2)
        collector.run_cycle()
        assert len(store.open_incidents()) == 1
        collector.run_cycle()
        assert store.open_incidents() == []
        resolved = store.incident_timeline()[0]
        assert resolved["state"] == "resolved"
        assert resolved["resolved_at"] is not None
        assert resolved["duration_seconds"] is not None

        # History keeps both the open and the resolved timestamp.
        assert store.counts()["incidents"] == 1
        assert store.counts()["check_results"] >= 8
        store.close()
    finally:
        service_a.httpd.server_close()
        service_b.stop()
        service_b.httpd.server_close()
