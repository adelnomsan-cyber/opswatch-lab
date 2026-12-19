# OpsWatch

A local infrastructure monitoring lab: two demo HTTP services, a Python
collector, Prometheus, Grafana, Alertmanager and a controlled outage drill that
produces a real incident record.

[![CI](https://github.com/adelnomsan-cyber/opswatch-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/adelnomsan-cyber/opswatch-lab/actions/workflows/ci.yml)

**Project page (architecture, screenshots, run instructions):**
<https://adelnomsan-cyber.github.io/opswatch-lab/>

**The live stack is local only.** There is no hosted demo and there will not be
one: a monitoring tool that probes hosts from the internet is a security
problem, and the point of this project is the lab itself. The project page shows
the dashboard, the incident timeline and the drill output captured from a real
run. To try it, run the compose stack on your machine (see
[Quick start](#6-quick-start-and-sample-data)).

---

## 1. Problem and audience

A small IT team has a handful of internal services and no monitoring. Two
questions come up after every outage: *did we notice before the users did?* and
*how long was it actually down?* Both need an answer that survives the incident:
a timestamp, a duration and a record that can be backed up.

Audience: the person who operates two or three services and wants a
comprehensible monitoring setup before reaching for a managed platform. It is
also the portfolio piece for a Fachinformatiker Systemintegration application:
networks, Linux services, monitoring, alerting and incident response in one
running system.

## 2. Demo

| | |
| --- | --- |
| ![Dashboard during the drill](screenshots/02-grafana-outage.png) | ![Incident timeline](screenshots/05-terminal-incidents.png) |

Dashboard and incident timeline from the recorded drill: `service-a` down, one
incident open, `service-b` unaffected. More screenshots and the full captured
output: [`docs/test-report.md`](docs/test-report.md) and the
[project page](https://adelnomsan-cyber.github.io/opswatch-lab/).

What the drill showed, in one line: stopping `service-a` opened exactly one
incident after three consecutive failed probes (recorded at
`2026-12-18T04:39:39.230Z`), the alert reached the local receiver, and restarting
the service closed the same incident after two successful probes with a
resolution time of about 31 seconds.

## 3. Features and scope

Implemented (the specification's MVP requirements):

| ID | Requirement | Where |
| --- | --- | --- |
| OW-01 | Compose starts two demo services, collector, Prometheus, Grafana and Alertmanager on private networks; only dashboard ports bind to localhost | `compose.yaml` |
| OW-02 | Collector probes named, allowlisted internal endpoints every 15 s with a 3 s timeout; records latency, availability and a bounded error code | `collector/opswatch/probe.py`, `engine.py` |
| OW-03 | Prometheus metrics and a provisioned Grafana dashboard showing uptime, latency, check count and active incidents | `grafana/`, `prometheus/` |
| OW-04 | Incident opens after 3 consecutive failures, resolves after 2 consecutive successes; history and timestamps persisted; collector absence alerted separately | `collector/opswatch/store.py`, `prometheus/rules/` |
| OW-05 | Runbook and script for a controlled outage, plus backup and restore of the incident history | `scripts/drill.py`, `scripts/backup.sh`, `scripts/restore.sh`, `docs/runbooks/` |
| OW-06 | Availability and downtime report: per target, the checks completed, probe availability with a coverage state, incidents, total downtime, longest outage and MTTR over any window | `opswatch report --days N`, `collector/opswatch/store.py` |

Also included: a status CLI (`opswatch status`, `opswatch incidents`), a local
webhook receiver that logs Alertmanager notifications, nginx in front of Grafana,
and policy tests that fail the build if a published port stops being localhost.

Deliberately out of scope: host or kernel metrics, log aggregation, tracing,
multi-node collectors, TLS, user management beyond one Grafana admin, and any
probing outside the lab's own Docker network.

## 4. Architecture and trade-offs

```
service-a ─┐                       ┌─► Prometheus ─► alert rules ─► Alertmanager ─► alert-receiver
           ├─► collector (15 s) ───┤                                      │
service-b ─┘      │  SQLite        └─► /metrics (9101)                   │
                  ▼                                                       ▼
            incident history  ◄────── Grafana dashboard ◄──── nginx ◄── operator (127.0.0.1:8080)
```

- `monitor_net` (internal): services, collector, Prometheus, Alertmanager,
  receiver - the probe plane, with no route out. `ui_net`: Prometheus,
  Alertmanager, Grafana, nginx - the dashboard plane, a normal bridge so Docker
  can publish `127.0.0.1:8080`, `:9090` and `:9093`.
- The collector publishes no port. Metrics are scraped inside the network.
- Incidents live in SQLite (one writer, WAL, transactional transitions, partial
  unique index for one open incident per target). Prometheus keeps the time
  series and evaluates alerts.

Trade-offs, in full in [`docs/architecture.md`](docs/architecture.md) and the two
ADRs:

- **SQLite instead of PostgreSQL.** Single node, one writer, and the incident
  history has to survive a restart without a second service to operate.
  [ADR 0002](docs/adr/0002-sqlite-incident-history.md)
- **Fixed target allowlist, no runtime URL input.** A monitoring tool that
  accepts a URL is an SSRF primitive. Adding a target is a reviewed diff.
  [ADR 0001](docs/adr/0001-network-segmentation-and-target-allowlist.md)
- **Alerts are not incidents.** An alert is momentary; an incident is stored
  history with an open time, a resolve time and a duration. Keeping them apart
  is what makes "how long was it down?" answerable.

## 5. Stack and versions

| Component | Version |
| --- | --- |
| Linux / Docker Compose | Compose v2 (`docker compose`), any recent Docker Engine |
| Python | 3.12.5 (collector image and CI) |
| prometheus-client | 0.20.0 (hash-pinned) |
| PyYAML | 6.0.2 (hash-pinned) |
| Prometheus | prom/prometheus:v2.53.2 |
| Alertmanager | prom/alertmanager:v0.27.0 |
| Grafana | grafana/grafana:11.1.4 |
| nginx | nginx:1.27.0-alpine |
| pytest / ruff | 9.2.0 / 0.17.8 |

## 6. Quick start and sample data

Prerequisites: Docker with Compose v2, and `make` (or run the scripts directly).

```bash
git clone https://github.com/adelnomsan-cyber/opswatch-lab.git
cd opswatch-lab
make env      # creates .env with a random Grafana admin password
make up       # builds the images, starts the lab, waits until everything is healthy
```

Then:

| What | Where |
| --- | --- |
| Dashboard | <http://127.0.0.1:8080> (user `opsadmin`, password from `.env`) |
| Prometheus | <http://127.0.0.1:9090> |
| Alertmanager | <http://127.0.0.1:9093> |
| Status CLI | `make status` |
| Incident timeline | `make incidents` |
| Availability and downtime report | `make report` (last 7 days) or `make report DAYS=30` |
| Controlled outage drill | `make drill` |
| Backup | `make backup` |

Sample data comes from the lab itself: the two demo services are real HTTP
services, and the drill creates the first incident. There is no seeded database
to import, which is the point: the history in the screenshots was produced by
running the system.

Stop it with `make down` (keeps volumes) or `docker compose down -v` (removes
the data volumes).

## 7. Tests and CI

```bash
python3 -m pip install pytest PyYAML prometheus-client ruff
make lint     # ruff check + ruff format --check
make test     # unit, integration, end-to-end and policy tests
```

CI (`.github/workflows/ci.yml`) runs five jobs on every push: lint and the test
suite on Python 3.12, `shellcheck` on the scripts, `docker compose config` plus
the policy tests, then a job that actually brings the stack up and runs the
outage drill, and a job that performs the clean-environment restore drill. Test
reports and drill output are uploaded as workflow artifacts.

Results of the recorded run, including the drill output and the numbers behind
the claims above: [`docs/test-report.md`](docs/test-report.md).

## 8. Security and privacy

- **No runtime target input.** Targets come from a read-only YAML file validated
  against a fixed allowlist (scheme, host, port, path). Redirects are refused.
- **No outbound network where it matters.** The probe plane (`monitor_net`) is
  `internal: true`, so nothing that probes or receives alerts can reach the
  internet. The dashboard plane is a bridge because Docker will not publish
  ports from an internal-only network; Grafana's analytics and update checks are
  disabled and nothing on it makes outbound calls.
- **Localhost-only exposure.** `127.0.0.1:8080`, `127.0.0.1:9090`,
  `127.0.0.1:9093`. A policy test fails the build if a published port is not
  localhost.
- **Hardened containers.** Non-root users, `read_only` root filesystems,
  `cap_drop: ALL`, `no-new-privileges`, no Docker socket, no privileged mode.
- **Secrets.** `.env` is git-ignored and generated locally; `.env.example` holds
  a placeholder only. No credentials in the repository.
- **Logs.** The collector logs target ids, result codes and durations; the demo
  services log method, path and status. No headers, no payloads, no client IPs.
- **No personal data.** No user accounts, no customer data, no third-party
  endpoints.

Threat model with residual risks: [`docs/threat-model.md`](docs/threat-model.md).

## 9. Known limitations and roadmap

- **Probe availability is not uptime.** The number says whether this lab could
  reach the endpoint, not whether a real user could use the service.
- **One collector, one writer.** Two collectors would need a shared database.
  A collector outage means no probes and no incidents for that window, which is
  visible but not backfilled.
- **No TLS and no authentication in front of Grafana.** Fine for localhost, not
  for anything else. Any deployment beyond localhost needs TLS and auth first.
- **Pinned tags, not digests.** Images are pinned to exact versions; digest
  pinning is the next step.
- **No silencing or escalation.** Alertmanager groups and dedupes, but there is
  no on-call schedule, no inhibition policy and no mute window.
- Roadmap: host metrics (node_exporter), a second collector with a shared
  database, digest-pinned images, and a Grafana annotation for incident
  open/resolve events.

## 10. License, authorship and credits

MIT, see [LICENSE](LICENSE). Author: Adel Eid
([@adelnomsan-cyber](https://github.com/adelnomsan-cyber)).

Built as a portfolio project from a written specification; the architecture,
implementation, tests and drill output in this repository were produced for this
project. Prometheus, Grafana, Alertmanager, nginx and Python are third-party
projects under their own licenses; no code was copied from them.

German summary: [README.de.md](README.de.md).
