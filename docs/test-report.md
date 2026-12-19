# Test report

Recorded: 2026-12-18, single Linux x86_64 machine, Python 3.10.12 for the local
runs, Python 3.12 in the images and in CI.

## What was run where

| Layer | How it was run | Where the evidence is |
| --- | --- | --- |
| Unit, integration, end-to-end, policy tests | `python3 -m pytest -q` on the build machine | this file, section "Test suite" |
| Lint | `ruff check .`, `ruff format --check .` | this file |
| Full stack (services, collector, Prometheus, Alertmanager, receiver, Grafana) | The same components and configuration files run as local processes, because the build machine has **no container runtime**. Prometheus 2.53.2, Alertmanager 0.27.0 and Grafana 11.1.4 are the upstream release binaries. | `artifacts/native/`, `screenshots/` |
| Compose stack, drill, clean-environment restore | GitHub Actions (`docker compose up --build` on an Ubuntu runner) | the `CI` workflow run and its `drill-artifacts` upload |

The container-level run is the authoritative one for OW-A1 (the specification
asks for `docker compose up --build`). The native run below proves the same
behaviour of the same code with the same configuration; the one difference is
noted in the caveats.

## Test suite

```
$ python3 -m pytest -q
75 passed
$ python3 -m ruff check .
All checks passed!
$ python3 -m ruff format --check .
28 files already formatted
```

| Area | Tests |
| --- | --- |
| Target allowlist (SSRF guard) | `tests/unit/test_config.py` - 11 rejected URL shapes, unknown service, host/service mismatch, duplicates, unexpected keys, target limit |
| Probe classification and timeout | `tests/unit/test_probe.py` - 200/404/500/redirect/bad payload/degraded payload, real timeout against a slow server, connection refused, exception-to-code mapping |
| Incident state machine | `tests/unit/test_engine.py` - opens exactly at the third failure, no duplicate open incident, resolves only after two successes, peer unaffected, counters rebuilt from history, availability `unknown` without checks, retention keeps open incidents |
| Storage | `tests/integration/test_store.py` - WAL mode, unique index blocks a second open incident, a failed transaction leaves no partial rows, backup/restore roundtrip, corrupt backup rejected, missing tables rejected |
| End to end | `tests/e2e/test_failure_recovery.py` - real demo service handler, real collector, real probes: stop A, incident at three failures, B untouched, restart A, resolve after two successes |
| Infrastructure policy | `tests/policy/test_compose_policy.py` - no privileged containers, no Docker socket, `cap_drop: ALL`, read-only filesystems, all published ports on 127.0.0.1, pinned image tags, internal networks, no default credentials, alert rules and dashboard panels present, no runtime URL input |
| Repository hygiene | `tests/policy/test_repository_hygiene.py` - required docs, CI without `continue-on-error`, `.env` ignored, README sections |

## Acceptance matrix

| Test | Criterion | Result | Evidence |
| --- | --- | --- | --- |
| OW-A1 | Compose starts a healthy lab; dashboard shows two targets | Pass (native run: two targets `UP`, collector scrape `UP`; compose run in CI) | `screenshots/01-grafana-baseline.png`, `artifacts/native/01-status-baseline.txt` |
| OW-A2 | Stopping service A opens exactly one incident after 3 consecutive failures; B unaffected | Pass: incident opened at `2026-12-18T04:42:35.767Z` with `failure_count=3`, B `HEALTHY` throughout. A second short run at `2026-12-18T04:46:26.508Z` reproduced it and is the source of the terminal screenshots | `artifacts/native/14-status-down.txt`, `15-incidents-timeline.txt`, `screenshots/06-terminal-status-down.png` |
| OW-A3 | Restoring A closes the incident after 2 successes; no duplicate open incidents | Pass: resolved at `2026-12-18T04:43:35.767Z`, duration 60 s, one row for service-a, zero open | `artifacts/native/08-incidents-recovered.txt` |
| OW-A4 | Stopping the collector produces a scrape failure; missing checks are not shown as healthy | Pass: `up{job="opswatch-collector"} == 0`, `OpsWatchCollectorDown` firing, probe-age panel climbs | `artifacts/native/09-collector-down-alerts.json`, `screenshots/04-grafana-collector-down.png` |
| OW-A5 | Restart the collector and restore a backup; persisted incident history is correct | Pass: backup of 22 checks and 1 incident, restored into a separate database, integrity `ok`, timeline identical | `artifacts/native/10-backup.json`, `11-restore.json`, `12-restore-verify.json`, `13-restored-timeline.txt` |
| OW-A6 | No arbitrary targets accepted; host ports local-only; CI tests policy and compose config | Pass: allowlist tests, policy tests, `docker compose config` in CI | `tests/unit/test_config.py`, `tests/policy/`, CI job `compose` |

## Drill transcript (excerpt)

Service A down, one incident open, service B untouched:

```
OPSWATCH STATUS ... (probe availability of local demo services, not contractual uptime)

TARGET      SERVICE    STATE     LAST CHECK  LATENCY   FAILS  OPEN INCIDENT             AVAIL 1H  AVAIL 24H
service-a   service-a  DOWN      12s ago     2.2ms     4      2026-12-18T04:42:35.767Z  42.9%     42.9%
service-b   service-b  HEALTHY   12s ago     2.1ms     0      -                         100.0%    100.0%

open incidents: 1   incidents stored: 1   checks stored: 14
```

Incident timeline after recovery:

```
ID   TARGET      STATE     OPENED AT                 RESOLVED AT               DURATION  LAST ERROR
1    service-a   resolved  2026-12-18T04:42:35.767Z  2026-12-18T04:43:35.767Z  60s       http_5xx
```

Alert path: the Prometheus rule `OpsWatchTargetDown` started firing at
`2026-12-18T04:42:40.082Z` (30 s after the first failed probe), Alertmanager
delivered both `OpsWatchIncidentOpen` and `OpsWatchTargetDown` to the local
receiver at `2026-12-18T04:42:50Z` (10 s `group_wait`), and the receiver wrote
them to its notification log:

```json
{"received_at": "2026-12-18T04:42:50Z", "status": "firing", "receiver": "local-receiver",
 "alerts": [{"status": "firing", "alertname": "OpsWatchTargetDown", "service": "service-a",
             "severity": "critical", "summary": "Probe for service-a is failing"}]}
```

Collector absence: with the collector stopped, `up{job="opswatch-collector"} == 0`
and `OpsWatchCollectorDown` fired, while the probe-age panel kept climbing - the
dashboard does not present the gap as healthy.

Backup and restore:

```json
{"event": "backup_complete", "integrity_check": "ok", "check_results": 22,
 "incidents": 1, "open_incidents": 0}
{"event": "restore_complete", "integrity_check": "ok", "check_results": 22,
 "incidents": 1, "open_incidents": 0}
```

## Caveats and what is not proven here

- **The native run goes through a local forwarding proxy.** The collector's
  allowlist only accepts `http://service-a:8080/health` and
  `http://service-b:8080/health`, so the container-less run maps those names to
  local ports with a small HTTP proxy. A stopped service therefore surfaces as
  `http_5xx` (the proxy answers 502) instead of the `conn_refused`/`timeout` the
  compose stack records when the container is stopped. The failure path, the
  thresholds and the incident logic are identical.
- **Grafana ran with anonymous viewer access** in the native run so the
  screenshots could be taken without a browser session. The compose stack has
  anonymous access off and an admin password from `.env`.
- **No load or performance claims.** The drill exercises one outage at a time
  with two targets. Nothing here measures how the collector behaves with
  hundreds of targets.
- **Container-level acceptance is the CI run**, not this file. The drill job
  brings the stack up with `docker compose up --build` and runs
  `scripts/drill.py`; its output is uploaded as a workflow artifact.
