#!/usr/bin/env bash
# Bring the lab up and wait until every container is healthy, then print status.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ ! -f .env ]]; then
  echo "missing .env; run scripts/gen-env.sh first" >&2
  exit 1
fi

docker compose up -d --build

echo "waiting for containers to become healthy"
deadline=$((SECONDS + 240))
while (( SECONDS < deadline )); do
  unhealthy="$(docker compose ps --format '{{.Name}} {{.Health}}' | grep -v -e ' healthy$' -e '^$' || true)"
  if [[ -z "$unhealthy" ]]; then
    break
  fi
  sleep 5
done

docker compose ps
if [[ -n "${unhealthy:-}" ]]; then
  echo "containers not healthy:" >&2
  echo "$unhealthy" >&2
  docker compose logs --tail 50 >&2
  exit 1
fi

scripts/status.sh
