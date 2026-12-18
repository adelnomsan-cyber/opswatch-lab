#!/usr/bin/env bash
# Create .env from .env.example with a random Grafana admin password.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

if [[ -f .env ]]; then
  echo ".env already exists; leaving it untouched"
  exit 0
fi

password="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
sed "s|^GRAFANA_ADMIN_PASSWORD=.*|GRAFANA_ADMIN_PASSWORD=${password}|" .env.example > .env
chmod 600 .env
echo "wrote .env with a generated Grafana admin password (not shown, stored in .env)"
