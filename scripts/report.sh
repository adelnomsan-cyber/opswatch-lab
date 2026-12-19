#!/usr/bin/env bash
# Availability and downtime report for the last 7 days (or --days N).
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

exec docker compose exec -T collector python -m opswatch.cli report "$@"
