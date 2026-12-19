"""The availability and downtime report (opswatch report)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from opswatch import cli
from opswatch.probe import ProbeResult
from opswatch.store import Store

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
INTERVAL = 15.0


def _store(tmp_path: Path) -> Store:
    return Store(tmp_path / "history.sqlite")


def _cycle(store: Store, at: datetime, down: bool, target: str = "service-a") -> None:
    store.record_cycle(
        [ProbeResult(target, not down, 5.0, None if not down else "timeout", 200 if not down else None)],
        open_after_failures=3,
        resolve_after_successes=2,
        checked_at=at,
    )


def _outage(store: Store, start: datetime, seconds: int, target: str = "service-a") -> None:
    """Three failures open an incident, two successes resolve it."""
    for step in range(3):
        _cycle(store, start + timedelta(seconds=step * INTERVAL), down=True, target=target)
    end = start + timedelta(seconds=seconds)
    for step in range(2):
        _cycle(store, end + timedelta(seconds=step * INTERVAL), down=False, target=target)


def test_report_counts_availability_downtime_and_mttr(tmp_path):
    store = _store(tmp_path)
    _outage(store, NOW - timedelta(hours=3), 60)
    _outage(store, NOW - timedelta(hours=2), 120)
    for step in range(10):
        _cycle(store, NOW - timedelta(minutes=5) + timedelta(seconds=step * INTERVAL), down=False)

    report = store.report(["service-a"], days=1, interval_seconds=INTERVAL, now=NOW)
    row = report["targets"][0]

    assert row["incidents"] == 2
    assert row["open_incidents"] == 0
    # an incident opens on the third failure and closes on the second success,
    # so each recorded duration is the outage length minus one interval
    assert row["downtime_seconds"] == 150.0
    assert row["mttr_seconds"] == 75.0
    assert row["longest_incident_seconds"] == 105.0
    assert row["state"] == "partial"  # 16 checks against 5760 expected in a day
    assert report["totals"]["incidents"] == 2
    assert report["totals"]["downtime_seconds"] == 150.0
    store.close()


def test_an_open_incident_counts_up_to_now(tmp_path):
    store = _store(tmp_path)
    for step in range(3):  # three failures open an incident that never resolves
        _cycle(store, NOW - timedelta(minutes=10) + timedelta(seconds=step * INTERVAL), down=True)
    report = store.report(["service-a"], days=1, interval_seconds=INTERVAL, now=NOW)
    row = report["targets"][0]

    assert row["open_incidents"] == 1
    assert row["mttr_seconds"] is None
    # opened after the third failure, so the downtime is measured from there
    assert 0 < row["downtime_seconds"] <= 600
    store.close()


def test_an_incident_from_before_the_window_is_clipped(tmp_path):
    store = _store(tmp_path)
    store.connection.execute(
        "INSERT INTO incidents (target_id, opened_at, resolved_at, state, failure_count, duration_seconds)"
        " VALUES ('service-a', ?, ?, 'resolved', 3, 3600)",
        (
            (NOW - timedelta(hours=10)).isoformat().replace("+00:00", "Z"),
            (NOW - timedelta(hours=9)).isoformat().replace("+00:00", "Z"),
        ),
    )
    report = store.report(["service-a"], days=0.2, interval_seconds=INTERVAL, now=NOW)
    row = report["targets"][0]

    assert row["incidents"] == 0  # opened and resolved before the window started
    assert row["downtime_seconds"] == 0.0
    store.close()


def test_a_target_without_history_reports_unknown_not_healthy(tmp_path):
    store = _store(tmp_path)
    report = store.report(["service-b"], days=7, interval_seconds=INTERVAL, now=NOW)

    assert report["targets"][0]["state"] == "unknown"
    assert report["targets"][0]["availability"] is None
    assert report["targets"][0]["downtime_seconds"] == 0.0
    store.close()


def test_report_cli_json(tmp_path, monkeypatch, capsys):
    store = _store(tmp_path)
    _outage(store, NOW - timedelta(hours=3), 60)
    store.close()
    targets = tmp_path / "targets.yaml"
    targets.write_text(
        "targets:\n"
        "  - id: service-a\n    service: service-a\n    url: http://service-a:8080/health\n"
        "  - id: service-b\n    service: service-b\n    url: http://service-b:8080/health\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("OPSWATCH_DB", str(tmp_path / "history.sqlite"))
    monkeypatch.setenv("OPSWATCH_INTERVAL_SECONDS", str(INTERVAL))

    code = cli.main(
        ["report", "--days", "1", "--json", "--db", str(tmp_path / "history.sqlite"), "--targets", str(targets)]
    )

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["window"]["days"] == 1
    assert [row["target_id"] for row in payload["targets"]] == ["service-a", "service-b"]
    assert payload["totals"]["incidents"] == 1
