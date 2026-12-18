#!/usr/bin/env bash
# Per-target state, consecutive failures and probe availability.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

exec docker compose exec -T collector python -m opswatch.cli status "$@"
