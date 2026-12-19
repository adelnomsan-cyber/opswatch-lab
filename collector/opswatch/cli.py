"""Operator CLI: status, incident timeline, backup, restore and verification."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .config import ConfigError, load_settings, load_targets
from .store import Store, isoformat, parse_timestamp

DEFAULT_TARGETS = Path("/etc/opswatch/targets.yaml")
STALE_AFTER_INTERVALS = 3.0


def _human_age(stamp: str | None, now: datetime) -> str:
    if not stamp:
        return "never"
    delta = now - parse_timestamp(stamp)
    seconds = int(delta.total_seconds())
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}m ago"
    return f"{seconds // 3600}h ago"


def _format_percent(value: float | None) -> str:
    return "unknown" if value is None else f"{value * 100:.1f}%"


def cmd_status(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(args.db)
    targets = load_targets(args.targets)
    now = datetime.now(timezone.utc)
    open_incidents = {row["target_id"]: row for row in store.open_incidents()}

    header = f"OPSWATCH STATUS {isoformat(now)}  (probe availability of local demo services, not contractual uptime)\n"
    rows = [
        f"{'TARGET':<12}{'SERVICE':<11}{'STATE':<10}{'LAST CHECK':<12}{'LATENCY':<10}"
        f"{'FAILS':<7}{'OPEN INCIDENT':<26}{'AVAIL 1H':<10}{'AVAIL 24H':<10}"
    ]
    unhealthy = 0
    for target in targets:
        state = store.target_state(target.id)
        last_check = state["last_check_at"] if state else None
        failures = state["consecutive_failures"] if state else 0
        incident = open_incidents.get(target.id)
        last_row = store.connection.execute(
            "SELECT duration_ms, success FROM check_results WHERE target_id = ?"
            " ORDER BY checked_at DESC, id DESC LIMIT 1",
            (target.id,),
        ).fetchone()
        latency = f"{last_row['duration_ms']:.1f}ms" if last_row else "-"
        stale = (
            last_check is None
            or (now - parse_timestamp(last_check)).total_seconds() > STALE_AFTER_INTERVALS * settings.interval_seconds
        )
        if incident is not None:
            label = "DOWN"
            unhealthy += 1
        elif stale:
            label = "UNKNOWN"
        elif failures:
            label = "DEGRADED"
        else:
            label = "HEALTHY"
        availability_1h = store.availability(target.id, 3600, settings.interval_seconds)
        availability_24h = store.availability(target.id, 86400, settings.interval_seconds)
        rows.append(
            f"{target.id:<12}{target.service:<11}{label:<10}{_human_age(last_check, now):<12}"
            f"{latency:<10}{failures:<7}"
            f"{(incident['opened_at'] if incident else '-'):<26}"
            f"{_format_percent(availability_1h['availability']):<10}"
            f"{_format_percent(availability_24h['availability']):<10}"
        )
    counts = store.counts()
    footer = (
        f"\nopen incidents: {counts['open_incidents']}   incidents stored: {counts['incidents']}"
        f"   checks stored: {counts['check_results']}"
    )
    print(header)
    print("\n".join(rows))
    print(footer)
    if args.json:
        payload = {
            "generated_at": isoformat(now),
            "targets": [
                {
                    "target_id": target.id,
                    "service": target.service,
                    "state": next(
                        (row.split()[2] for row in rows if row.startswith(target.id)),
                        "UNKNOWN",
                    ),
                    "availability_1h": store.availability(target.id, 3600, settings.interval_seconds),
                }
                for target in targets
            ],
            "counts": counts,
        }
        print(json.dumps(payload, indent=2, default=str))
    store.close()
    return 1 if unhealthy else 0


def _human_duration(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    return f"{seconds // 3600}h {(seconds % 3600) // 60}m"


def cmd_report(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(args.db)
    targets = load_targets(args.targets)
    report = store.report(
        [target.id for target in targets],
        days=args.days,
        interval_seconds=settings.interval_seconds,
    )
    names = {target.id: target.service for target in targets}
    store.close()
    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0
    window = report["window"]
    print(
        f"OPSWATCH REPORT  {window['from']} .. {window['to']}  ({window['days']} days; "
        "probe availability of local demo services, not contractual uptime)\n"
    )
    print(
        f"{'TARGET':<12}{'SERVICE':<12}{'CHECKS':<9}{'AVAIL':<9}{'STATE':<10}"
        f"{'INCIDENTS':<11}{'DOWNTIME':<11}{'LONGEST':<10}{'MTTR':<8}"
    )
    for row in report["targets"]:
        print(
            f"{row['target_id']:<12}{names.get(row['target_id'], '-'):<12}"
            f"{row['completed_checks']:<9}{_format_percent(row['availability']):<9}"
            f"{row['state']:<10}{row['incidents']:<11}"
            f"{_human_duration(row['downtime_seconds']):<11}"
            f"{_human_duration(row['longest_incident_seconds']):<10}"
            f"{_human_duration(row['mttr_seconds']):<8}"
        )
    totals = report["totals"]
    print(
        f"\nTotal: {totals['incidents']} incident(s), {totals['open_incidents']} still open, "
        f"downtime {_human_duration(totals['downtime_seconds'])}, "
        f"mean time to resolve {_human_duration(totals['mttr_seconds'])}."
    )
    print("Downtime comes from the incident records, not from failed probes.")
    return 0


def cmd_incidents(args: argparse.Namespace) -> int:
    store = Store(args.db)
    rows = store.incident_timeline(limit=args.limit)
    if not rows:
        print("[]" if args.json else "No incidents recorded.")
        store.close()
        return 0
    if not args.json:
        print(f"{'ID':<5}{'TARGET':<12}{'STATE':<10}{'OPENED AT':<26}{'RESOLVED AT':<26}{'DURATION':<10}{'LAST ERROR'}")
    for row in [] if args.json else rows:
        duration = f"{row['duration_seconds']:.0f}s" if row["duration_seconds"] is not None else "open"
        print(
            f"{row['id']:<5}{row['target_id']:<12}{row['state']:<10}{row['opened_at']:<26}"
            f"{(row['resolved_at'] or '-'):<26}{duration:<10}{row['error_code'] or '-'}"
        )
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "id": row["id"],
                        "target_id": row["target_id"],
                        "state": row["state"],
                        "opened_at": row["opened_at"],
                        "resolved_at": row["resolved_at"],
                        "duration_seconds": row["duration_seconds"],
                        "failure_count": row["failure_count"],
                        "error_code": row["error_code"],
                    }
                    for row in rows
                ],
                indent=2,
            )
        )
    store.close()
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    source = Path(args.db)
    if not source.exists():
        print(f"error: database {source} does not exist", file=sys.stderr)
        return 2
    destination = Path(args.out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".partial")
    if temporary.exists():
        temporary.unlink()
    # SQLite online backup API: consistent copy while the collector keeps writing.
    with (
        sqlite3.connect(str(source)) as origin,
        sqlite3.connect(str(temporary)) as target,
    ):
        origin.backup(target)
    check = sqlite3.connect(str(temporary))
    integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
    counts = {
        "check_results": check.execute("SELECT COUNT(*) FROM check_results").fetchone()[0],
        "incidents": check.execute("SELECT COUNT(*) FROM incidents").fetchone()[0],
        "open_incidents": check.execute("SELECT COUNT(*) FROM incidents WHERE state = 'open'").fetchone()[0],
    }
    check.close()
    if integrity != "ok":
        temporary.unlink(missing_ok=True)
        print(f"error: backup failed integrity check: {integrity}", file=sys.stderr)
        return 3
    temporary.replace(destination)
    print(
        json.dumps(
            {
                "event": "backup_complete",
                "source": str(source),
                "backup": str(destination),
                "bytes": destination.stat().st_size,
                "integrity_check": integrity,
                **counts,
            },
            indent=2,
        )
    )
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    source = Path(args.source)
    destination = Path(args.db)
    if not source.exists():
        print(f"error: backup {source} does not exist", file=sys.stderr)
        return 2
    try:
        check = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
        required = {"check_results", "incidents", "target_state"}
        missing = required - tables
        counts = {}
        if not missing and integrity == "ok":
            counts = {
                "check_results": check.execute("SELECT COUNT(*) FROM check_results").fetchone()[0],
                "incidents": check.execute("SELECT COUNT(*) FROM incidents").fetchone()[0],
                "open_incidents": check.execute("SELECT COUNT(*) FROM incidents WHERE state = 'open'").fetchone()[0],
            }
        check.close()
    except sqlite3.DatabaseError as exc:
        print(f"error: backup is not a readable SQLite database: {exc}", file=sys.stderr)
        return 3
    if integrity != "ok":
        print(f"error: backup failed integrity check: {integrity}", file=sys.stderr)
        return 3
    if missing:
        print(f"error: backup is missing tables: {sorted(missing)}", file=sys.stderr)
        return 4
    destination.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(destination) + suffix)
        if sidecar.exists():
            sidecar.unlink()
    temporary = destination.with_suffix(destination.suffix + ".restore")
    shutil.copyfile(source, temporary)
    temporary.replace(destination)
    print(
        json.dumps(
            {
                "event": "restore_complete",
                "backup": str(source),
                "database": str(destination),
                "integrity_check": integrity,
                **counts,
            },
            indent=2,
        )
    )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    store = Store(args.db)
    integrity = store.connection.execute("PRAGMA integrity_check").fetchone()[0]
    journal_mode = store.connection.execute("PRAGMA journal_mode").fetchone()[0]
    counts = store.counts()
    print(
        json.dumps(
            {
                "event": "verify",
                "database": str(args.db),
                "integrity_check": integrity,
                "journal_mode": journal_mode,
                "version": __version__,
                **counts,
            },
            indent=2,
        )
    )
    store.close()
    return 0 if integrity == "ok" else 3


def cmd_targets(args: argparse.Namespace) -> int:
    try:
        targets = load_targets(args.targets)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for target in targets:
        print(f"{target.id:<12}{target.service:<11}{target.url}")
    return 0


def cmd_probe_once(args: argparse.Namespace) -> int:
    from .probe import probe

    settings = load_settings()
    targets = load_targets(args.targets)
    results = [probe(target, settings.probe_timeout_seconds) for target in targets]
    for result in results:
        print(
            f"{result.target_id:<12}{'ok' if result.success else 'fail':<6}"
            f"{result.duration_ms:>8.1f}ms  {result.error_code or ''}"
        )
    return 0 if all(result.success for result in results) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="opswatch", description="OpsWatch operator CLI")
    parser.add_argument("--db", default=None, help="SQLite database path (default: $OPSWATCH_DB_PATH)")
    parser.add_argument(
        "--targets",
        default=str(DEFAULT_TARGETS),
        help="targets YAML file (read-only allowlist)",
    )
    # The same options are accepted after the subcommand too, so both
    # `opswatch --db X status` and `opswatch status --db X` work.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--db", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    shared.add_argument("--targets", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", parents=[shared], help="per-target state and availability")
    status.add_argument("--json", action="store_true", help="also print a JSON summary")
    status.set_defaults(func=cmd_status)

    incidents = sub.add_parser("incidents", parents=[shared], help="incident timeline")
    report = sub.add_parser("report", parents=[shared], help="availability and downtime for a window")
    report.add_argument("--days", type=int, default=7, help="window length in days (default: 7)")
    report.add_argument("--json", action="store_true", help="machine-readable output")
    report.set_defaults(func=cmd_report)
    incidents.add_argument("--limit", type=int, default=50)
    incidents.add_argument("--json", action="store_true", help="machine-readable output")
    incidents.set_defaults(func=cmd_incidents)

    backup = sub.add_parser("backup", parents=[shared], help="consistent online backup with integrity check")
    backup.add_argument("--out", required=True, help="destination file")
    backup.set_defaults(func=cmd_backup)

    restore = sub.add_parser("restore", parents=[shared], help="restore a backup after verifying it")
    restore.add_argument("--source", required=True, help="backup file to restore")
    restore.set_defaults(func=cmd_restore)

    verify = sub.add_parser("verify", parents=[shared], help="integrity check and row counts")
    verify.set_defaults(func=cmd_verify)

    targets = sub.add_parser("targets", parents=[shared], help="print the validated allowlist")
    targets.set_defaults(func=cmd_targets)

    probe_once = sub.add_parser("probe-once", parents=[shared], help="run one probe cycle and print results")
    probe_once.set_defaults(func=cmd_probe_once)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "db", None) is None:
        args.db = load_settings().database_path
    if getattr(args, "targets", None) is None:
        args.targets = str(DEFAULT_TARGETS)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
