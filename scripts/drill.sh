#!/usr/bin/env bash
# Controlled outage drill: stop service A, watch the incident, restore it,
# then check the collector-outage alert and the backup/restore path.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ ! -f .env ]]; then
  echo "missing .env; run scripts/gen-env.sh first" >&2
  exit 1
fi

scripts/smoke.sh
exec python3 scripts/drill.py "$@"
