# Runbook: backup and restore the incident history

The incident history is a single SQLite file in the `opswatch-data` volume at
`/data/opswatch.db`. The collector keeps writing while a backup runs; the backup
uses the SQLite online backup API, so the copy is consistent.

## Backup

```bash
make backup
# writes backups/opswatch-<UTC timestamp>.db and prints a JSON summary:
# {"event": "backup_complete", "integrity_check": "ok", "incidents": 1, ...}
```

The script runs inside the collector container and copies the result out. A
backup that fails `PRAGMA integrity_check` is deleted and the command exits
non-zero.

## Restore

```bash
make restore BACKUP=backups/opswatch-20261218T041500Z.db
```

What the script does:

1. Stops the collector (no writes during the restore).
2. Copies the backup into the container.
3. Runs `opswatch.cli restore`, which checks `PRAGMA integrity_check`, checks
   that `check_results`, `incidents` and `target_state` exist, and only then
   replaces the database file.
4. Runs `opswatch.cli verify` on the restored database.
5. Starts the collector again.

A corrupt file, a file that is not a database, or a database missing tables is
rejected and the running database is left untouched.

## Restore into a clean environment

```bash
make restore-drill
```

This is the acceptance test for OW-A5: back up, `docker compose down -v`
(destroying all volumes), rebuild the lab, restore, then print the restored
incident timeline. It is destructive by design.

## Retention

- Check results: 7 days (`OPSWATCH_RETENTION_CHECKS_DAYS`).
- Resolved incidents: 30 days (`OPSWATCH_RETENTION_INCIDENTS_DAYS`).
- Open incidents are never pruned.

Pruning runs at most once per hour from the collector.
