# DMScreen — developer commands.
# Run `make` or `make help` to list every target.

SHELL := /bin/sh

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin

HOST ?= 127.0.0.1
PORT ?= 8000
APP  ?= main:app

REF_DATA    := data/5etools/data
DB          := data/5etools.db
FETCH_FLAG  := data/5etools/.fetch-changed
TIMESTAMP   := $(shell date +%Y%m%d-%H%M%S)
FETCH_JOBS  ?= 6

.DEFAULT_GOAL := help
.PHONY: help venv install install-dev run serve test test-v test-file fetch-data etl update data-status migrate backup dirs check check-no-data clean clean-data purge-db distclean

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage: make <target>\n\nTargets:\n"} /^[a-zA-Z0-9_-]+:.*?##/ { printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

venv: $(BIN)/python ## Create the local virtualenv (.venv)

$(BIN)/python:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install --upgrade pip

install: venv ## Install runtime dependencies
	$(BIN)/python -m pip install -r requirements.txt

install-dev: install ## Install runtime and test dependencies
	$(BIN)/python -m pip install pytest httpx

run: venv ## Run the dev server with auto-reload
	$(BIN)/uvicorn $(APP) --reload --host $(HOST) --port $(PORT)

serve: venv ## Run the server without auto-reload on all interfaces
	$(BIN)/uvicorn $(APP) --host 0.0.0.0 --port $(PORT)

test: venv ## Run the test suite
	$(BIN)/python -m pytest -q

test-v: venv ## Run the test suite verbosely
	$(BIN)/python -m pytest -v

test-file: venv ## Run one test file: make test-file FILE=tests/test_smoke.py
	@test -n "$(FILE)" || { echo "Usage: make test-file FILE=tests/test_smoke.py"; exit 2; }
	$(BIN)/python -m pytest -v $(FILE)

fetch-data: ## Download/refresh 5e.tools reference JSON (gitignored)
	$(PYTHON) scripts/fetch_5etools.py --jobs $(FETCH_JOBS)

etl: ## Rebuild the 5e.tools reference DB (needs data/5etools/data)
	@test -d $(REF_DATA) || { echo "Missing $(REF_DATA) — run 'make fetch-data' first."; exit 2; }
	$(PYTHON) scripts/etl_5etools.py

update: backup ## Backup, fetch changed 5e.tools JSON, rebuild reference tables
	@$(MAKE) --no-print-directory fetch-data
	@$(MAKE) --no-print-directory etl

data-status: ## Show reference-data cache and database status
	@$(PYTHON) scripts/fetch_5etools.py --status

migrate: venv ## Migrate campaign.db into data/5etools.db (drops user-data tables)
	@echo "WARNING: this drops and re-copies users, campaigns, npcs, sessions_tbl, maps, map_tokens in $(DB)."
	$(BIN)/python scripts/migrate_campaign.py

backup: ## Back up data/5etools.db into data/backups/ (skips if missing)
	@if [ ! -f $(DB) ]; then \
		echo "No database at $(DB) yet; skipping backup."; \
	else \
		mkdir -p data/backups; \
		$(PYTHON) -c "import sqlite3; src=sqlite3.connect('$(DB)'); dst=sqlite3.connect('data/backups/5etools-$(TIMESTAMP).db'); src.backup(dst); dst.close(); src.close(); print('Backed up to data/backups/5etools-$(TIMESTAMP).db')"; \
	fi

dirs: ## Create runtime directories (data/, static/uploads/)
	@mkdir -p data static/uploads
	@echo "Runtime directories ready."

check: check-no-data venv ## Syntax-check the app and run the tests
	$(BIN)/python -m compileall -q main.py scripts tests
	$(BIN)/python -m pytest -q

check-no-data: ## Fail if copyrighted data or uploads are tracked by git
	@tracked="$$(git ls-files -- data static/uploads | grep -v '^static/uploads/\.gitkeep$$' || true)"; \
	if [ -n "$$tracked" ]; then \
		echo "Refusing to continue: copyrighted data or uploads are tracked:"; \
		echo "$$tracked"; \
		exit 1; \
	fi

clean-data: ## Remove fetched 5e.tools JSON cache (keeps the database)
	@rm -rf $(REF_DATA) data/5etools/.fetch-state.json $(FETCH_FLAG)
	@echo "Reference JSON cache removed."

purge-db: ## Delete data/5etools.db and all user data (requires CONFIRM=1)
	@test "$(CONFIRM)" = "1" || { echo "Refusing to delete $(DB). Re-run with CONFIRM=1."; exit 2; }
	@rm -f $(DB) $(DB)-wal $(DB)-shm
	@echo "Deleted $(DB)."

clean: ## Remove caches and build artifacts (keeps data/)
	@rm -rf __pycache__ .pytest_cache build dist *.egg-info
	@find . -path ./$(VENV) -prune -o -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@find . -path ./$(VENV) -prune -o -type f -name '*.py[co]' -delete 2>/dev/null || true

distclean: clean ## Remove caches and the virtualenv (keeps data/)
	@rm -rf $(VENV)
