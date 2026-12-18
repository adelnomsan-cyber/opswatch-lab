#!/usr/bin/env bash
# Consistent online backup of the incident history, copied out of the volume.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
name="/data/backups/opswatch-${stamp}.db"
mkdir -p backups

docker compose exec -T collector mkdir -p /data/backups
docker compose exec -T collector python -m opswatch.cli backup --out "$name"
docker compose cp "collector:${name}" "backups/opswatch-${stamp}.db"
echo "backup written to backups/opswatch-${stamp}.db"
