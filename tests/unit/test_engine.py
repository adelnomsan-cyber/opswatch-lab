"""Incident state machine: thresholds, duplicates, reconstruction and availability."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from opswatch.config import Settings, Target
from opswatch.engine import Collector
from opswatch.probe import ProbeResult
from opswatch.store import Store, isoformat

TARGETS = [
    Target(id="service-a", service="service-a", url="http://service-a:8080/health"),
    Target(id="service-b", service="service-b", url="http://service-b:8080/health"),
]


def settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        interval_seconds=15.0,
        probe_timeout_seconds=3.0,
        open_after_failures=3,
        resolve_after_successes=2,
        retention_checks_days=7,
        retention_incidents_days=30,
        metrics_port=9101,
        database_path=tmp_path / "opswatch.db",
        max_workers=2,
    )
    base.update(overrides)
    return Settings(**base)


class ScriptedProbe:
    """Returns queued results per target, repeating the last one when the queue is empty."""

    def __init__(self, script: dict[str, list[bool]]) -> None:
        self.script = {key: list(value) for key, value in script.items()}

    def __call__(self, target: Target, timeout_seconds: float) -> ProbeResult:
        queue = self.script.get(target.id) or [True]
        success = queue.pop(0) if len(queue) > 1 else queue[0]
        return ProbeResult(target.id, success, 12.5, None if success else "timeout", None)


def make_collector(tmp_path: Path, script: dict[str, list[bool]]) -> tuple[Collector, Store]:
    store = Store(tmp_path / "opswatch.db")
    collector = Collector(TARGETS, settings(tmp_path), store, probe_fn=ScriptedProbe(script))
    return collector, store


def test_incident_opens_on_third_failure_and_only_once(tmp_path):
    collector, store = make_collector(tmp_path, {"service-a": [False, False, False, False, False]})
    collector.run_cycle()
    collector.run_cycle()
    assert store.open_incidents() == [], "no incident before the third consecutive failure"
    collector.run_cycle()
    incidents = store.open_incidents()
    assert len(incidents) == 1
    assert incidents[0]["failure_count"] == 3
    collector.run_cycle()
    collector.run_cycle()
    assert len(store.open_incidents()) == 1, "further failures must not open a second incident"
    assert store.counts()["incidents"] == 1


def test_incident_resolves_after_two_successes(tmp_path):
    collector, store = make_collector(tmp_path, {"service-a": [False, False, False, True, True, True]})
    for _ in range(3):
        collector.run_cycle()
    assert len(store.open_incidents()) == 1
    collector.run_cycle()
    assert len(store.open_incidents()) == 1, "one success is not enough to resolve"
    collector.run_cycle()
    assert store.open_incidents() == []
    row = store.connection.execute("SELECT * FROM incidents").fetchone()
    assert row["state"] == "resolved"
    assert row["resolved_at"] is not None
    assert row["duration_seconds"] >= 0


def test_peer_target_is_unaffected(tmp_path):
    collector, store = make_collector(tmp_path, {"service-a": [False, False, False]})
    for _ in range(3):
        collector.run_cycle()
    state_b = store.target_state("service-b")
    assert state_b["consecutive_failures"] == 0
    assert state_b["last_result"] == "success"
    assert [row["target_id"] for row in store.open_incidents()] == ["service-a"]


def test_counters_are_rebuilt_from_history(tmp_path):
    collector, store = make_collector(tmp_path, {"service-a": [False, False]})
    collector.run_cycle()
    collector.run_cycle()
    store.connection.execute("DELETE FROM target_state")
    store.reconstruct_state(["service-a", "service-b"], open_after_failures=3)
    assert store.target_state("service-a")["consecutive_failures"] == 2
    assert store.target_state("service-b")["consecutive_failures"] == 0


def test_availability_reports_unknown_without_checks(tmp_path):
    _, store = make_collector(tmp_path, {})
    result = store.availability("service-a", window_seconds=3600, interval_seconds=15)
    assert result["state"] == "unknown"
    assert result["availability"] is None


def test_availability_uses_completed_checks_only(tmp_path):
    collector, store = make_collector(tmp_path, {"service-a": [True, True, False, True]})
    for _ in range(4):
        collector.run_cycle()
    result = store.availability("service-a", window_seconds=3600, interval_seconds=15)
    assert result["completed_checks"] == 4
    assert result["successful_checks"] == 3
    assert result["availability"] == 0.75
    assert result["state"] in {"partial", "measured"}


def test_retention_prunes_old_checks_and_keeps_open_incidents(tmp_path):
    collector, store = make_collector(tmp_path, {"service-a": [False, False, False]})
    for _ in range(3):
        collector.run_cycle()
    old = isoformat(datetime.now(timezone.utc) - timedelta(days=40))
    store.connection.execute("UPDATE check_results SET checked_at = ?", (old,))
    store.connection.execute("UPDATE incidents SET opened_at = ?", (old,))
    deleted = store.prune(checks_days=7, incidents_days=30)
    assert deleted["checks_deleted"] == 6
    assert deleted["incidents_deleted"] == 0, "an open incident is never pruned"
    assert store.counts()["incidents"] == 1


def test_cycle_summary_reports_transitions(tmp_path):
    collector, _ = make_collector(tmp_path, {"service-a": [False, False, False]})
    collector.run_cycle()
    collector.run_cycle()
    summary = collector.run_cycle()
    entry = summary["targets"]["service-a"]
    assert entry["success"] is False
    assert entry["consecutive_failures"] == 3
    assert entry["incident_opened"] is not None
