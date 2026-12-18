"""SQLite persistence, backup and restore."""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone

import pytest
from opswatch import cli
from opswatch.probe import ProbeResult
from opswatch.store import Store


def fill(store: Store, failures: int = 3) -> None:
    results = [ProbeResult("service-a", False, 12.0, "timeout", None) for _ in range(failures)]
    results.append(ProbeResult("service-b", True, 8.0, None, 200))
    store.record_cycle(results, open_after_failures=3, resolve_after_successes=2)


def test_wal_mode_and_schema(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    assert store.connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    tables = {
        row[0] for row in store.connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    assert {"check_results", "incidents", "target_state", "schema_meta"} <= tables
    store.close()


def test_unique_index_prevents_two_open_incidents(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    fill(store)
    with pytest.raises(sqlite3.IntegrityError):
        store.connection.execute(
            "INSERT INTO incidents (target_id, opened_at, state, failure_count) VALUES ('service-a', ?, 'open', 4)",
            (datetime.now(timezone.utc).isoformat(),),
        )
    store.close()


def test_cycle_is_atomic(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    fill(store, failures=1)
    before = store.counts()
    try:
        with store.transaction() as conn:
            conn.execute(
                "INSERT INTO check_results (target_id, checked_at, success, duration_ms)"
                " VALUES ('service-a', '2026-01-01T00:00:00.000Z', 0, 1.0)"
            )
            raise RuntimeError("simulated write failure")
    except RuntimeError:
        pass
    assert store.counts() == before, "a failed transaction must not leave partial rows"
    store.close()


def test_backup_and_restore_roundtrip(tmp_path, capsys):
    store = Store(tmp_path / "db.sqlite")
    fill(store)
    expected = store.counts()
    store.close()

    backup_path = tmp_path / "backup.db"
    assert cli.cmd_backup(argparse.Namespace(db=str(tmp_path / "db.sqlite"), out=str(backup_path))) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["integrity_check"] == "ok"
    assert payload["incidents"] == expected["incidents"]

    restored = tmp_path / "restored.db"
    assert cli.cmd_restore(argparse.Namespace(source=str(backup_path), db=str(restored))) == 0
    capsys.readouterr()
    check = Store(restored)
    assert check.counts() == expected
    assert check.connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    check.close()


def test_restore_rejects_corrupt_backup(tmp_path, capsys):
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is not a database")
    code = cli.cmd_restore(argparse.Namespace(source=str(corrupt), db=str(tmp_path / "x.db")))
    capsys.readouterr()
    assert code != 0
    assert not (tmp_path / "x.db").exists()


def test_restore_rejects_missing_tables(tmp_path, capsys):
    empty = tmp_path / "empty.db"
    connection = sqlite3.connect(empty)
    connection.execute("CREATE TABLE unrelated (id INTEGER)")
    connection.commit()
    connection.close()
    code = cli.cmd_restore(argparse.Namespace(source=str(empty), db=str(tmp_path / "y.db")))
    capsys.readouterr()
    assert code == 4
    assert not (tmp_path / "y.db").exists()


def test_incident_timeline_is_ordered(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    fill(store)
    rows = store.incident_timeline()
    assert len(rows) == 1
    assert rows[0]["target_id"] == "service-a"
    store.close()
