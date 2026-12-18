# Security policy

## What this project is

OpsWatch is a local lab. It monitors two demo containers inside its own Docker
network and nothing else. There is no public deployment, no user accounts and
no customer data.

## Reporting a problem

Open a private security advisory in this repository
(`Security` -> `Report a vulnerability`) or open an issue if the problem is not
sensitive. Please include the commit you tested, the command you ran and what
you expected.

This is a portfolio project, not a supported product. There is no bug bounty
and no response-time commitment, but reports are read.

## Scope that is by design

- The collector probes only the fixed allowlist in `collector/config/targets.yaml`.
  Adding a target means editing that file and rebuilding the collector.
- All dashboard ports bind to `127.0.0.1`.
- The lab has no outbound internet access: both Docker networks are `internal`.
- Grafana runs with sign-up disabled and anonymous access off; the admin
  password comes from `.env`, which is not committed.

## Out of scope

- Running this configuration on a public host. Any external deployment needs
  TLS, authentication in front of every port, and a review of the compose file.
- Vulnerabilities in third-party images (`prom/prometheus`, `grafana/grafana`,
  `nginx`, `python`). Dependabot watches them; report upstream issues upstream.
