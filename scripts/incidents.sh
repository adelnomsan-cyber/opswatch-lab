#!/usr/bin/env bash
# Incident timeline from the collector's SQLite history.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

exec docker compose exec -T collector python -m opswatch.cli incidents "$@"
