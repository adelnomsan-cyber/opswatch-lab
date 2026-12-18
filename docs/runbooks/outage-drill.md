# Runbook: controlled outage drill

Purpose: prove that the lab detects an outage, opens exactly one incident, does
not disturb the second service, resolves the incident on recovery, and that the
history can be backed up and restored.

Expected duration: 4 to 6 minutes with the default 15 s interval.

## Preconditions

- `make up` has run and `make status` shows two `HEALTHY` targets.
- `make incidents` shows an empty or known timeline.

## Steps

1. Note the baseline.
   ```bash
   make status
   make incidents
   ```
2. Stop demo service A. This is a controlled outage inside the lab, not a
   network scan.
   ```bash
   docker compose stop service-a
   ```
3. Watch the incident open. Three consecutive failures at a 15 s interval means
   roughly 45 seconds.
   ```bash
   make status        # service-a: DOWN, open incident timestamp, FAILS 3
   make incidents     # one open incident for service-a
   ```
4. Check the alert path.
   ```bash
   curl -s localhost:9090/api/v1/alerts | jq '.data.alerts[] | {name: .labels.alertname, state}'
   curl -s localhost:9093/api/v2/alerts | jq '.[] | {name: .labels.alertname, status: .status.state}'
   docker compose exec -T alert-receiver cat /data/notifications.jsonl | tail -n 2
   ```
   Expect `OpsWatchTargetDown` and `OpsWatchIncidentOpen` firing, and a
   notification line in the receiver.
5. Restore the service.
   ```bash
   docker compose start service-a
   ```
6. Watch the incident close after two consecutive successes (about 30 seconds).
   ```bash
   make incidents     # state resolved, resolved_at set, duration_seconds > 0
   make status        # service-a: HEALTHY, open incident "-"
   ```
7. Confirm the second target was never affected.
   ```bash
   make incidents     # no rows for service-b
   ```
8. Back up the history.
   ```bash
   make backup
   ```
9. Prove the backup restores.
   ```bash
   make restore-drill   # destructive: wipes volumes, rebuilds, restores
   ```

## Rollback

`docker compose start service-a` restores the service. If a drill leaves the lab
in a bad state, `docker compose down -v && make up` rebuilds from scratch; the
incident history is lost unless it was backed up first.

## What "failed" looks like

- An incident does not open after 90 seconds: check `docker compose logs
  collector` for probe errors and `make status` for the error code.
- Two incidents open for the same target: the partial unique index should make
  this impossible; treat it as a bug and capture the database.
- `service-b` shows failures during the drill: the outage was not contained.
