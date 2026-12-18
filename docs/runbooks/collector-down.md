# Runbook: the collector is down

Symptom: the Grafana panel "Collector scrape" is red, `OpsWatchCollectorDown`
is firing, and every "Targets up" panel freezes at its last value.

Why it matters: the collector is the only thing that probes the targets. Without
it, target health is **unknown**, not healthy. The dashboard shows probe age
(`time() - opswatch_last_check_timestamp_seconds`) rising for exactly this
reason.

## Triage

1. Is the container running?
   ```bash
   docker compose ps collector
   docker compose logs --tail 50 collector
   ```
2. Did the configuration get rejected at startup? Look for
   `{"event": "config_rejected", "error": ...}`. The collector exits with code 2
   if `targets.yaml` fails validation, which is deliberate: a bad allowlist must
   not start.
3. Is the database writable?
   ```bash
   docker compose exec -T collector python -m opswatch.cli verify
   ```
   An integrity failure or a read-only volume shows up here.
4. Is Prometheus itself healthy?
   ```bash
   curl -s localhost:9090/-/healthy
   curl -s 'localhost:9090/api/v1/query?query=up'
   ```

## Recovery

```bash
docker compose restart collector
make status
```

On restart the collector rebuilds the consecutive-failure counters from
`check_results` if `target_state` is empty, so an incident that was two failures
in does not silently reset. Probe counters (`opswatch_checks_total`) restart at
zero by design; the dashboard labels that panel accordingly.

If the database is corrupt:

```bash
make backup                     # keep a copy of whatever is there
make restore BACKUP=backups/<last-good>.db
```

## After recovery

- Confirm the incident history is intact: `make incidents`.
- If an outage happened while the collector was down, there is no incident row
  for it. Say so in the incident notes instead of inventing one.
