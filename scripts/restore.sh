#!/usr/bin/env bash
# Restore a backup into the running lab after verifying it.
# Usage: scripts/restore.sh backups/opswatch-20260101T000000Z.db
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ $# -ne 1 ]]; then
  echo "usage: $0 <backup-file>" >&2
  exit 2
fi
backup_file="$1"
if [[ ! -f "$backup_file" ]]; then
  echo "backup file not found: $backup_file" >&2
  exit 2
fi

docker compose stop collector
docker compose cp "$backup_file" "collector:/data/restore.db"
docker compose run --rm --no-deps --entrypoint python collector \
  -m opswatch.cli restore --source /data/restore.db --db /data/opswatch.db
docker compose run --rm --no-deps --entrypoint python collector \
  -m opswatch.cli verify --db /data/opswatch.db
docker compose start collector
echo "restore complete; the collector is running again"
