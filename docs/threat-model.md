# Threat model

Scope: the local OpsWatch lab as shipped in this repository. Out of scope: any
public deployment, the host operating system, and vulnerabilities in the
upstream images themselves.

## Assets

1. The operator's host: nothing in the lab may be usable to reach it.
2. The incident history (SQLite): integrity matters, because it is the evidence
   the lab produces.
3. The Grafana admin credential in `.env`.
4. The lab's own network position: it must not become a probe or proxy for
   third-party systems.

## Trust boundaries

| Boundary | Crossing | Control |
| --- | --- | --- |
| Host → lab | `127.0.0.1:8080` (nginx), `127.0.0.1:9090` (Prometheus), `127.0.0.1:9093` (Alertmanager) | Localhost-only bindings, no other published ports |
| Lab → internet | only the UI plane, which needs a publishable bridge | `monitor_net` is `internal: true`; the UI plane holds Grafana, nginx, Prometheus and Alertmanager, with Grafana analytics and update checks disabled |
| Collector → target | fixed allowlist only | URL validation at startup, no runtime input, redirects refused |
| Prometheus → collector | scrape of `/metrics` on `monitor_net` | No authentication needed inside the network; the collector publishes no host port |
| Alertmanager → receiver | webhook to `alert-receiver:8085` | Internal network only, body size capped |
| Operator → Grafana | HTTP on localhost | Admin password from `.env`, anonymous access off, sign-up off |

## Threats and mitigations

| # | Threat | Mitigation | Residual risk |
| --- | --- | --- | --- |
| T1 | Server-side request forgery: the collector is pointed at metadata endpoints or internal hosts | No runtime URL input; allowlist on scheme, host, port and path; redirects refused; isolated network with no route out | Someone with write access to `targets.yaml` and the ability to rebuild the image can add a target. Mitigated by review, not by code |
| T2 | The lab is used as a scanning or DDoS tool | Fixed two-target allowlist, no port scanning code, no user-supplied hosts, `internal` networks | None within the shipped configuration |
| T3 | Container escape or privilege escalation | `no-new-privileges`, `cap_drop: ALL`, non-root users, `read_only` root filesystems, no Docker socket mount, no privileged containers | Kernel-level escapes are out of scope; keep the Docker engine patched |
| T4 | Credential leak through Git | `.env` git-ignored, `.env.example` contains a placeholder, Grafana password is generated locally by `scripts/gen-env.sh` | An operator can still commit `.env` manually; `git status` before committing is the control |
| T5 | Secret or PII leakage through logs | Collector logs contain target ids, result codes and durations only; demo services log method, path and status, not headers; receiver stores alert labels and annotations only | Alert annotations are authored in the rules file, so no external data enters them |
| T6 | Dashboard exposed beyond localhost | Only `127.0.0.1` bindings; policy test fails the build if a published port is not localhost | A user editing `compose.yaml` can bypass it; CI catches it |
| T7 | Corrupted or forged incident history | One writer, transactional updates, partial unique index, integrity check before and after backup/restore | Local disk corruption is out of scope beyond the integrity check |
| T8 | Alert fatigue or missed alert | Grouping by service and alert name, `send_resolved`, separate alert for collector absence, `for:` windows aligned with the incident thresholds | No silencing or escalation policy in the MVP |
| T9 | Malicious webhook payload into the receiver | Body size cap (256 KiB), JSON parse with error handling, only known fields extracted, no shell or file path from payload | The receiver trusts the internal network |
| T10 | Stale data presented as healthy | Dashboard panels show probe age; `status` reports `unknown`/`partial` when checks are missing; a stale-incident alert exists | An operator reading only the big green panel could still misread it; the panel descriptions say what the value means |

## Assumptions

- The host running Docker is trusted and single-user.
- Ports `8080`, `9090`, `9093` are free on localhost.
- No data from outside the lab is ingested: no customer data, no production
  credentials, no real service endpoints.

## Not covered

- TLS and authentication in front of Grafana. Needed for any deployment beyond
  localhost; the compose file is deliberately local-only.
- Multi-user access control inside Grafana. One admin, no viewers in the MVP.
- Supply-chain integrity of the images beyond pinned tags. Digests would be the
  next step.
