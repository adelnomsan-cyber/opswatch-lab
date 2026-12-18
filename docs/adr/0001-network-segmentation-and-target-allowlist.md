# ADR 0001: Network segmentation and a fixed target allowlist

- Status: accepted
- Date: 2026-12-18
- Deciders: project author

## Context

A monitoring tool that accepts a URL is an SSRF primitive: whoever can set the
target can make the collector request internal services, cloud metadata
endpoints, or arbitrary internet hosts. A portfolio project that scans third
party systems is also a legal and ethical problem.

## Decision

1. Targets are defined in `collector/config/targets.yaml`, mounted read-only
   into the container. There is no HTTP API, no CLI flag and no environment
   variable that accepts a target URL at runtime.
2. Every target is validated at startup against a fixed allowlist: scheme
   `http`, host `service-a` or `service-b`, port `8080`, path `/health`, no
   query, no fragment, no credentials in the URL.
3. Probes refuse redirects. A 3xx response is a failed probe
   (`redirect_blocked`), so a compromised demo service cannot redirect the
   collector somewhere else.
4. Compose defines two `internal: true` networks, so containers have no route
   to the internet and no route to the host.
5. The collector publishes no port. Metrics are scraped over `monitor_net`.

## Consequences

- Adding a target means editing one file and rebuilding the collector. That is
  the point: the change is reviewable in a diff.
- The collector cannot monitor anything outside its own Docker network. For a
  real environment the allowlist would be generated from inventory, with the
  same validation applied.
- Tests can assert the guard directly (`tests/unit/test_config.py`,
  `tests/policy/test_compose_policy.py`), which is what makes it a control
  rather than a comment.
