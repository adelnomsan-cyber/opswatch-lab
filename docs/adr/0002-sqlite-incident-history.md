# ADR 0002: SQLite for incident history, Prometheus for metrics

- Status: accepted
- Date: 2026-12-18
- Deciders: project author

## Context

Prometheus is good at "what was the value at time T" and bad at "give me the
incident record with an open time, a resolve time and a duration, and let me
back it up". Incidents also have to survive a collector restart, a collector
replacement and a restore into a clean environment.

Options considered:

1. Derive incidents from Prometheus history with recording rules. Cheap to
   build, but the open/resolve thresholds become queries, the "one open incident
   per target" rule becomes an expression, and the record disappears when the
   Prometheus volume is wiped or the retention window passes.
2. PostgreSQL. Correct for multi-writer, but adds a service to operate and
   backup for a single-node lab.
3. SQLite in WAL mode on a named volume, one writer (the collector).

## Decision

Option 3. The collector owns the database file. Every cycle writes the check
results, updates the per-target counters and applies the incident transition in
a single `BEGIN IMMEDIATE` transaction. A partial unique index enforces at most
one open incident per target. Backup uses the SQLite online backup API, then
`PRAGMA integrity_check`, then an atomic rename; restore verifies integrity and
the expected tables before replacing the file.

## Consequences

- Incident history is a single file: easy to copy, verify and restore, and it
  survives a collector restart with its counters.
- Only one process may write. A second collector would need a different design
  (or PostgreSQL), which is documented as a limitation rather than hidden.
- Prometheus keeps its own 7-day retention for the time series; SQLite keeps
  checks for 7 days and incidents for 30 days, both configurable.
