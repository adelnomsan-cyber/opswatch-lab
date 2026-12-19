"""SQLite persistence for check results, incidents and per-target state.

One writer (the collector engine), WAL mode, and a single transaction per check
so an incident open/resolve can never be applied twice or half-way.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .probe import ProbeResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS check_results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target_id   TEXT    NOT NULL,
    checked_at  TEXT    NOT NULL,
    success     INTEGER NOT NULL CHECK (success IN (0, 1)),
    duration_ms REAL    NOT NULL,
    error_code  TEXT
);
CREATE INDEX IF NOT EXISTS idx_check_results_target_time
    ON check_results (target_id, checked_at);

CREATE TABLE IF NOT EXISTS incidents (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    target_id        TEXT    NOT NULL,
    opened_at        TEXT    NOT NULL,
    resolved_at      TEXT,
    state            TEXT    NOT NULL CHECK (state IN ('open', 'resolved')),
    failure_count    INTEGER NOT NULL,
    error_code       TEXT,
    duration_seconds REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_open_incident_per_target
    ON incidents (target_id) WHERE state = 'open';
CREATE INDEX IF NOT EXISTS idx_incidents_opened_at ON incidents (opened_at);

CREATE TABLE IF NOT EXISTS target_state (
    target_id             TEXT PRIMARY KEY,
    consecutive_failures  INTEGER NOT NULL DEFAULT 0,
    consecutive_successes INTEGER NOT NULL DEFAULT 0,
    last_result           TEXT,
    last_check_at         TEXT,
    last_error_code       TEXT,
    updated_at            TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

SCHEMA_VERSION = "1"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def isoformat(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class Store:
    def __init__(self, database_path: str | Path) -> None:
        self.path = Path(database_path)
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.path), timeout=10.0, isolation_level=None, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=NORMAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.executescript(SCHEMA)
        self.connection.execute(
            "INSERT OR IGNORE INTO schema_meta (key, value) VALUES ('schema_version', ?)",
            (SCHEMA_VERSION,),
        )

    def close(self) -> None:
        self.connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield self.connection
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise
        else:
            self.connection.execute("COMMIT")

    # ---------------------------------------------------------------- writes
    def record_cycle(
        self,
        results: list[ProbeResult],
        open_after_failures: int,
        resolve_after_successes: int,
        checked_at: datetime | None = None,
    ) -> dict[str, dict]:
        """Persist one cycle atomically and apply the incident state machine."""
        moment = checked_at or utcnow()
        stamp = isoformat(moment)
        transitions: dict[str, dict] = {}
        with self.transaction() as conn:
            for result in results:
                conn.execute(
                    "INSERT INTO check_results (target_id, checked_at, success, duration_ms, error_code)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (
                        result.target_id,
                        stamp,
                        1 if result.success else 0,
                        result.duration_ms,
                        result.error_code,
                    ),
                )
                state = conn.execute(
                    "SELECT consecutive_failures, consecutive_successes FROM target_state WHERE target_id = ?",
                    (result.target_id,),
                ).fetchone()
                failures = state["consecutive_failures"] if state else 0
                successes = state["consecutive_successes"] if state else 0
                if result.success:
                    successes += 1
                    failures = 0
                else:
                    failures += 1
                    successes = 0

                opened = None
                resolved = None
                if failures >= open_after_failures:
                    existing = conn.execute(
                        "SELECT id FROM incidents WHERE target_id = ? AND state = 'open'",
                        (result.target_id,),
                    ).fetchone()
                    if existing is None:
                        cursor = conn.execute(
                            "INSERT INTO incidents"
                            " (target_id, opened_at, resolved_at, state, failure_count, error_code)"
                            " VALUES (?, ?, NULL, 'open', ?, ?)",
                            (result.target_id, stamp, failures, result.error_code),
                        )
                        opened = {"incident_id": cursor.lastrowid, "opened_at": stamp}

                if successes >= resolve_after_successes:
                    open_incident = conn.execute(
                        "SELECT id, opened_at FROM incidents WHERE target_id = ? AND state = 'open'",
                        (result.target_id,),
                    ).fetchone()
                    if open_incident is not None:
                        opened_at = parse_timestamp(open_incident["opened_at"])
                        duration = max((moment - opened_at).total_seconds(), 0.0)
                        conn.execute(
                            "UPDATE incidents SET state = 'resolved', resolved_at = ?, duration_seconds = ?"
                            " WHERE id = ?",
                            (stamp, round(duration, 3), open_incident["id"]),
                        )
                        resolved = {
                            "incident_id": open_incident["id"],
                            "resolved_at": stamp,
                            "duration_seconds": round(duration, 3),
                        }

                conn.execute(
                    "INSERT INTO target_state (target_id, consecutive_failures, consecutive_successes,"
                    " last_result, last_check_at, last_error_code, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(target_id) DO UPDATE SET"
                    "  consecutive_failures = excluded.consecutive_failures,"
                    "  consecutive_successes = excluded.consecutive_successes,"
                    "  last_result = excluded.last_result,"
                    "  last_check_at = excluded.last_check_at,"
                    "  last_error_code = excluded.last_error_code,"
                    "  updated_at = excluded.updated_at",
                    (
                        result.target_id,
                        failures,
                        successes,
                        "success" if result.success else "failure",
                        stamp,
                        result.error_code,
                        stamp,
                    ),
                )
                transitions[result.target_id] = {
                    "failures": failures,
                    "successes": successes,
                    "opened": opened,
                    "resolved": resolved,
                }
        return transitions

    def reconstruct_state(self, target_ids: list[str], open_after_failures: int) -> None:
        """Rebuild consecutive counters from stored history after a hard stop."""
        with self.transaction() as conn:
            for target_id in target_ids:
                rows = conn.execute(
                    "SELECT success FROM check_results WHERE target_id = ? ORDER BY checked_at DESC, id DESC LIMIT ?",
                    (target_id, max(open_after_failures, 20)),
                ).fetchall()
                failures = 0
                successes = 0
                for row in rows:
                    if row["success"]:
                        if failures:
                            break
                        successes += 1
                    else:
                        if successes:
                            break
                        failures += 1
                conn.execute(
                    "INSERT INTO target_state (target_id, consecutive_failures, consecutive_successes,"
                    " updated_at) VALUES (?, ?, ?, ?)"
                    " ON CONFLICT(target_id) DO UPDATE SET"
                    "  consecutive_failures = excluded.consecutive_failures,"
                    "  consecutive_successes = excluded.consecutive_successes,"
                    "  updated_at = excluded.updated_at",
                    (target_id, failures, successes, isoformat(utcnow())),
                )

    def prune(self, checks_days: int, incidents_days: int, now: datetime | None = None) -> dict[str, int]:
        moment = now or utcnow()
        checks_cutoff = isoformat(moment - timedelta(days=checks_days))
        incidents_cutoff = isoformat(moment - timedelta(days=incidents_days))
        with self.transaction() as conn:
            checks = conn.execute("DELETE FROM check_results WHERE checked_at < ?", (checks_cutoff,)).rowcount
            incidents = conn.execute(
                "DELETE FROM incidents WHERE state = 'resolved' AND opened_at < ?",
                (incidents_cutoff,),
            ).rowcount
        return {"checks_deleted": checks, "incidents_deleted": incidents}

    # ----------------------------------------------------------------- reads
    def target_states(self) -> list[sqlite3.Row]:
        return self.connection.execute("SELECT * FROM target_state ORDER BY target_id").fetchall()

    def target_state(self, target_id: str) -> sqlite3.Row | None:
        return self.connection.execute("SELECT * FROM target_state WHERE target_id = ?", (target_id,)).fetchone()

    def open_incidents(self) -> list[sqlite3.Row]:
        return self.connection.execute("SELECT * FROM incidents WHERE state = 'open' ORDER BY opened_at").fetchall()

    def incident_timeline(self, limit: int = 50) -> list[sqlite3.Row]:
        return self.connection.execute("SELECT * FROM incidents ORDER BY opened_at DESC LIMIT ?", (limit,)).fetchall()

    def availability(
        self,
        target_id: str,
        window_seconds: int,
        interval_seconds: float,
        now: datetime | None = None,
    ) -> dict:
        """Probe availability for a window; gaps are reported as unknown, never healthy."""
        since = isoformat((now or utcnow()) - timedelta(seconds=window_seconds))
        row = self.connection.execute(
            "SELECT COUNT(*) AS completed, COALESCE(SUM(success), 0) AS successes,"
            " MIN(checked_at) AS first_check, MAX(checked_at) AS last_check"
            " FROM check_results WHERE target_id = ? AND checked_at >= ?",
            (target_id, since),
        ).fetchone()
        completed = int(row["completed"] or 0)
        successes = int(row["successes"] or 0)
        expected = max(int(window_seconds / interval_seconds), 1)
        coverage = completed / expected
        if completed == 0:
            state = "unknown"
        elif coverage < 0.5:
            state = "partial"
        else:
            state = "measured"
        return {
            "target_id": target_id,
            "window_seconds": window_seconds,
            "completed_checks": completed,
            "successful_checks": successes,
            "expected_checks": expected,
            "coverage_ratio": round(coverage, 3),
            "availability": round(successes / completed, 4) if completed else None,
            "state": state,
            "first_check": row["first_check"],
            "last_check": row["last_check"],
        }

    def incident_summary(self, since: datetime, now: datetime | None = None) -> dict[str, dict]:
        """Incidents and downtime that overlap the window [since, now], per target.

        Downtime is taken from the incident records rather than from failed
        probes: an incident is the moment the system decided this was an outage,
        so this is the number that answers "how long was it down". An incident
        still open counts up to ``now``; one that opened before the window is
        clipped at ``since``.
        """
        moment = now or utcnow()
        rows = self.connection.execute(
            "SELECT target_id, opened_at, resolved_at, state, duration_seconds FROM incidents"
            " WHERE opened_at <= ? AND (state = 'open' OR resolved_at >= ?)",
            (isoformat(moment), isoformat(since)),
        ).fetchall()
        summary: dict[str, dict] = {}
        for row in rows:
            start = max(parse_timestamp(row["opened_at"]), since)
            end = moment if row["state"] == "open" else min(parse_timestamp(row["resolved_at"]), moment)
            overlap = max((end - start).total_seconds(), 0.0)
            entry = summary.setdefault(
                row["target_id"],
                {
                    "incidents": 0,
                    "open_incidents": 0,
                    "downtime_seconds": 0.0,
                    "longest_seconds": 0.0,
                    "resolved_durations": [],
                },
            )
            entry["incidents"] += 1
            entry["downtime_seconds"] += overlap
            if row["state"] == "open":
                entry["open_incidents"] += 1
            if row["duration_seconds"] is not None:
                entry["resolved_durations"].append(float(row["duration_seconds"]))
                entry["longest_seconds"] = max(entry["longest_seconds"], float(row["duration_seconds"]))
            else:
                entry["longest_seconds"] = max(entry["longest_seconds"], overlap)
        return summary

    def report(self, target_ids: list[str], days: int, interval_seconds: float, now: datetime | None = None) -> dict:
        """Availability and downtime per target over the last ``days`` days."""
        moment = now or utcnow()
        since = moment - timedelta(days=days)
        window_seconds = max(int((moment - since).total_seconds()), 1)
        incidents = self.incident_summary(since, moment)
        targets = []
        for target_id in target_ids:
            availability = self.availability(target_id, window_seconds, interval_seconds, now=moment)
            stats = incidents.get(
                target_id,
                {
                    "incidents": 0,
                    "open_incidents": 0,
                    "downtime_seconds": 0.0,
                    "longest_seconds": 0.0,
                    "resolved_durations": [],
                },
            )
            durations = stats["resolved_durations"]
            targets.append(
                {
                    "target_id": target_id,
                    "availability": availability["availability"],
                    "state": availability["state"],
                    "completed_checks": availability["completed_checks"],
                    "failed_checks": availability["completed_checks"] - availability["successful_checks"],
                    "coverage_ratio": availability["coverage_ratio"],
                    "incidents": stats["incidents"],
                    "open_incidents": stats["open_incidents"],
                    "downtime_seconds": round(stats["downtime_seconds"], 1),
                    "longest_incident_seconds": round(stats["longest_seconds"], 1),
                    "mttr_seconds": round(sum(durations) / len(durations), 1) if durations else None,
                }
            )
        all_durations = [value for stats in incidents.values() for value in stats["resolved_durations"]]
        return {
            "window": {"from": isoformat(since), "to": isoformat(moment), "days": days},
            "targets": targets,
            "totals": {
                "incidents": sum(item["incidents"] for item in targets),
                "open_incidents": sum(item["open_incidents"] for item in targets),
                "downtime_seconds": round(sum(item["downtime_seconds"] for item in targets), 1),
                "mttr_seconds": round(sum(all_durations) / len(all_durations), 1) if all_durations else None,
            },
        }

    def counts(self) -> dict[str, int]:
        checks = self.connection.execute("SELECT COUNT(*) AS c FROM check_results").fetchone()["c"]
        incidents = self.connection.execute("SELECT COUNT(*) AS c FROM incidents").fetchone()["c"]
        open_incidents = self.connection.execute("SELECT COUNT(*) AS c FROM incidents WHERE state = 'open'").fetchone()[
            "c"
        ]
        return {
            "check_results": int(checks),
            "incidents": int(incidents),
            "open_incidents": int(open_incidents),
        }
