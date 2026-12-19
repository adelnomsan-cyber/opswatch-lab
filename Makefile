.DEFAULT_GOAL := help
SHELL := /bin/bash

.PHONY: help env up down logs status incidents report backup restore drill restore-drill test lint format verify clean

help: ## show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

env: ## create .env with a random Grafana password
	@scripts/gen-env.sh

up: ## build and start the lab, wait until healthy
	@scripts/smoke.sh

down: ## stop the lab (keeps volumes)
	@docker compose down

logs: ## follow container logs
	@docker compose logs -f --tail 50

status: ## per-target state and probe availability
	@scripts/status.sh

incidents: ## incident timeline
	@scripts/incidents.sh

report: ## availability, downtime and MTTR for the last 7 days (DAYS=N to change)
	@scripts/report.sh $(if $(DAYS),--days $(DAYS),)

backup: ## consistent backup of the incident history
	@scripts/backup.sh

restore: ## restore a backup: make restore BACKUP=backups/<file>.db
	@test -n "$(BACKUP)" || (echo "usage: make restore BACKUP=backups/<file>.db" && exit 2)
	@scripts/restore.sh "$(BACKUP)"

drill: ## controlled outage drill (OW-A1..OW-A5)
	@scripts/drill.sh

restore-drill: ## back up, wipe the volumes, rebuild and restore (destructive)
	@scripts/restore-drill.sh

test: ## run the test suite
	@python3 -m pytest -q

lint: ## ruff lint and format check
	@python3 -m ruff check .
	@python3 -m ruff format --check .

format: ## apply ruff fixes and formatting
	@python3 -m ruff check --fix .
	@python3 -m ruff format .

verify: ## integrity check of the running database
	@docker compose exec -T collector python -m opswatch.cli verify

clean: ## remove local artifacts and caches
	@rm -rf artifacts .pytest_cache .ruff_cache
	@find . -name '__pycache__' -type d -prune -exec rm -rf {} +
