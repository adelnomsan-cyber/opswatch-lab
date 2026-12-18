#!/usr/bin/env bash
# OW-A5 in a clean environment: back up, destroy the volumes, rebuild, restore.
# Destructive: it deletes the lab's SQLite and Prometheus data.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

echo "== 1/5 back up the current incident history"
scripts/backup.sh
latest="$(find backups -maxdepth 1 -name '*.db' -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)"
echo "using $latest"

echo "== 2/5 destroy the lab including its volumes"
docker compose down -v

echo "== 3/5 rebuild the lab from scratch"
scripts/smoke.sh

echo "== 4/5 restore the backup into the fresh volume"
scripts/restore.sh "$latest"

echo "== 5/5 compare restored history with the backup"
python3 - "$latest" <<'PY'
import json
import sqlite3
import sys

backup = sqlite3.connect(sys.argv[1])
print("backup   incidents:", backup.execute("SELECT COUNT(*) FROM incidents").fetchone()[0])
print("backup   checks:   ", backup.execute("SELECT COUNT(*) FROM check_results").fetchone()[0])
backup.close()
PY
scripts/incidents.sh
echo "restore drill finished"
