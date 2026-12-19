# Demo script (45 to 90 seconds)

Everything here runs on one machine. No hosted demo exists: the lab is local by
design, because a monitoring tool that probes hosts from the internet is not
something to publish.

## Before you record

```bash
make env      # creates .env with a random Grafana password
make up       # builds and starts the lab, waits until every container is healthy
```

Open the dashboard at <http://127.0.0.1:8080> and sign in as `opsadmin` with the
password from `.env`. Open a second terminal for the CLI.

## The take (about 70 seconds)

1. **Show the baseline (10 s).** Dashboard: two targets up, latency p95, zero
   incidents. Terminal: `make status` shows `HEALTHY` for both.
2. **Break something (5 s).** `docker compose stop service-a`.
3. **Show detection (20 s).** The "Targets up" panel turns red on the first
   failed probe; after three consecutive failures (about 45 s at a 15 s
   interval) "Active incidents" goes to 1 and `make incidents` shows one open
   incident with a timestamp.
4. **Show the alert (10 s).** Alertmanager shows `OpsWatchTargetDown` and
   `OpsWatchIncidentOpen` firing; the receiver log has the webhook payload.
5. **Recover (15 s).** `docker compose start service-a`. After two consecutive
   successes the incident closes; the timeline shows `resolved` with a duration.
6. **Show the collector gap (10 s).** `docker compose stop collector`. The
   "Collector scrape" panel goes red, `OpsWatchCollectorDown` fires, and the
   probe-age panel climbs. Restart it: everything recovers, incident history is
   unchanged.
7. **Close on the backup (10 s).** `make backup` prints an integrity-checked
   backup summary; `make restore-drill` proves it restores into a clean lab.

## If something goes wrong while recording

- `docker compose logs -f collector` shows every probe cycle as one JSON line.
- `make status` is the fastest check that the lab is doing what it should.
- `docker compose down -v && make up` resets everything except backups in
  `backups/`.

## Screenshots in this repository

`screenshots/` contains captures from a full run of the same components without
a container runtime (the build machine for this release had none): Grafana with
the provisioned dashboard, the terminal status output before, during and after
the outage, and the incident timeline. `docs/test-report.md` says exactly which
commands produced them.

## The report: how long was it down?

`opswatch status` answers "is it up now", `opswatch incidents` answers "what
happened", and `opswatch report` answers the question the two of them cannot:
how much downtime a window actually contained.

```bash
make report            # last 7 days
make report DAYS=30    # any window
```

Real output, from a database with two recorded outages on `service-a`:

```
OPSWATCH REPORT  2026-12-18T16:34:40.780Z .. 2026-12-19T16:34:40.780Z  (1 days; probe availability of local demo services, not contractual uptime)

TARGET      SERVICE     CHECKS   AVAIL    STATE     INCIDENTS  DOWNTIME   LONGEST   MTTR    
service-a   service-a   250      97.6%    partial   2          1m 45s     1m 20s    52s     
service-b   service-b   240      100.0%   partial   0          0s         0s        -       

Total: 2 incident(s), 0 still open, downtime 1m 45s, mean time to resolve 52s.
Downtime comes from the incident records, not from failed probes.
```

Three deliberate choices:

- **Downtime comes from the incident records, not from failed probes.** A probe
  that failed twice and recovered was noise; an incident is the point where the
  system decided this was an outage, so the duration it stored is the duration
  reported.
- **Availability always carries its coverage.** `state` is `measured`,
  `partial` or `unknown`: a window with three checks in it cannot claim 100%
  uptime, and the report says so instead of printing a confident number.
- **An open incident counts up to now**, and a window that starts mid-incident
  counts only the overlap, so a long outage is not attributed to the wrong day.
