# Architecture

OpsWatch is a small, self-contained monitoring lab. It answers three questions
for a two-service setup: is the service up, how fast does it answer, and when it
broke, what exactly happened and for how long.

## Components

| Component | Image / runtime | Role | Published port |
| --- | --- | --- | --- |
| `service-a`, `service-b` | `python:3.12.5-slim-bookworm` + `services/app/server.py` | Demo HTTP services with `/health` | none |
| `collector` | `python:3.12.5-slim-bookworm` + `collector/opswatch` | Probes the allowlist every 15 s, stores history, opens/closes incidents, exposes metrics | none (9101 on `monitor_net`) |
| `prometheus` | `prom/prometheus:v2.53.2` | Scrapes the collector every 5 s, evaluates alert rules | `127.0.0.1:9090` |
| `alertmanager` | `prom/alertmanager:v0.27.0` | Groups and routes firing alerts | `127.0.0.1:9093` |
| `alert-receiver` | `python:3.12.5-slim-bookworm` + `alertmanager/receiver/receiver.py` | Local webhook sink that writes notifications to a volume | none |
| `grafana` | `grafana/grafana:11.1.4` | Provisioned dashboard | none (3000 on `ui_net`) |
| `nginx` | `nginx:1.27.0-alpine` | Reverse proxy and the only dashboard entry point | `127.0.0.1:8080` |

## Processing sequence

```
service-a ─┐                       ┌─► Prometheus ─► alert rules ─► Alertmanager ─► alert-receiver
           ├─► collector (15 s) ───┤                                      │
service-b ─┘      │  SQLite        └─► /metrics (9101)                   │
                  ▼                                                       ▼
            incident history  ◄────── Grafana dashboard ◄──── nginx ◄── operator (127.0.0.1:8080)
```

Mermaid version of the same picture:

```mermaid
flowchart LR
  A[service-a /health] --> C[collector]
  B[service-b /health] --> C
  C -->|opswatch_* metrics| P[Prometheus]
  C -->|check_results, incidents| S[(SQLite volume)]
  P -->|alert rules| AM[Alertmanager]
  AM -->|webhook| R[alert-receiver]
  G[Grafana] -->|PromQL| P
  N[nginx :8080] --> G
```

## Networks

- `monitor_net` (`internal: true`): `service-a`, `service-b`, `collector`,
  `prometheus`, `alertmanager`, `alert-receiver`. This is where probes, scrapes
  and webhook delivery happen. No container on this network has a route out.
- `ui_net` (normal bridge): `prometheus`, `alertmanager`, `grafana`, `nginx`.
  Docker does not publish ports for containers attached only to internal
  networks, and the operator needs the dashboard and the two inspection ports on
  `127.0.0.1`, so this plane is a regular bridge. Nothing that probes or
  receives alerts sits on `ui_net` except Prometheus and Alertmanager, which
  only expose read endpoints.

The only host-reachable ports are bound to `127.0.0.1`: nginx `8080`, Prometheus
`9090`, Alertmanager `9093`. Grafana itself is not published.

## Probe cycle

1. The collector starts a cycle every `OPSWATCH_CHECK_INTERVAL_SECONDS` (15 s).
2. Each allowlisted target is probed by a bounded thread pool
   (`OPSWATCH_MAX_WORKERS`, default 4) with a 3 s timeout.
3. A probe is successful only for HTTP 200 with a JSON body containing
   `"status": "ok"`. Redirects are refused, not followed.
4. Failures are classified into a fixed set of codes: `timeout`,
   `conn_refused`, `dns_error`, `tls_error`, `http_4xx`, `http_5xx`,
   `redirect_blocked`, `bad_payload`, `network_error`.
5. Results and state transitions are written in one SQLite transaction
   (WAL mode, one writer). Cycles never overlap: if a cycle overruns the
   interval, the next one starts immediately and the overrun counter increases.

## Incident model

| Field | Meaning |
| --- | --- |
| `id` | Row id |
| `target_id` | Which allowlisted target |
| `opened_at` | UTC timestamp of the check that reached the failure threshold |
| `resolved_at` | UTC timestamp of the check that reached the success threshold |
| `state` | `open` or `resolved` |
| `failure_count` | Consecutive failures at the moment the incident opened |
| `duration_seconds` | Resolution time, computed from the two timestamps |

A partial unique index (`WHERE state = 'open'`) makes a second open incident for
the same target impossible at the database level, not only in application code.

Thresholds: an incident opens on the third consecutive failure and resolves
after two consecutive successes. Both are configurable, and both are stored per
target so a collector restart does not lose the count: the counters live in
`target_state` and are rebuilt from `check_results` if that table is empty.

## Alerts versus incidents

- An **incident** is stored history: it has an open time, a resolve time and a
  duration. It survives collector restarts and backups.
- An **alert** is a momentary evaluation by Prometheus. It fires while
  `opswatch_target_up == 0` for 30 s, and resolves when the expression goes
  false. Alertmanager's `send_resolved: true` produces a second notification.

The two are deliberately separate: an alert that resolves is not proof that the
incident history is intact, and an incident row does not tell you whether
Prometheus was running at that moment. Collector absence is detected from
Prometheus itself (`up{job="opswatch-collector"} == 0`), because the collector
cannot report its own death.

## Availability

`opswatch status` reports availability as *successful scheduled checks divided
by completed checks* over a window. Expected checks are derived from the
configured interval. When fewer than half the expected checks exist, the state
is reported as `partial`; with no checks at all it is `unknown`. Missing data is
never displayed as healthy.

This measures **probe availability**, not contractual uptime: it says whether
this lab could reach the endpoint, not whether the service was usable for a real
user.

## Trade-offs

- **SQLite instead of PostgreSQL.** The lab is single-node with one writer, and
  the incident history must survive a container restart without another service
  to operate. SQLite in WAL mode with a named volume gives that for free. The
  cost is that the collector is the only writer; a multi-collector setup would
  need a real database.
- **Pull probes instead of push from the services.** Pull matches how the
  operator thinks about the problem ("can I reach it?"), and it needs no code in
  the demo services. The cost is that probe results are only as good as the
  collector's own health, which is why collector absence has its own alert.
- **Prometheus for metrics, SQLite for history.** Prometheus is the right tool
  for time series and alerting, but its retention and query model are a poor fit
  for "show me the incident that opened at 10:04 and closed at 10:09". Keeping
  the incident table in SQLite makes that a single query and a backup file.
- **nginx in front of Grafana.** One published port instead of several, one
  place for security headers, and Grafana stays off the host network. The nginx
  container is the one exception to "no capabilities": its entrypoint starts as
  root to prepare the cache directories and then drops to the nginx user, which
  needs `CHOWN`, `SETGID`, `SETUID` and `DAC_OVERRIDE`. Every other capability
  stays dropped, the root filesystem is read-only and `no-new-privileges` is
  set.
