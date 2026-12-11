PYTHON_BOOTSTRAP ?= $(shell command -v python3.13 || command -v python3.12)
VENV := .venv
PY := $(VENV)/bin/python
COMPOSE := docker compose --env-file .env
export PYTHONDONTWRITEBYTECODE := 1

.PHONY: setup setup-ocr env up migrate down api worker seed-synthetic openapi test test-offline lint demo eval verify-fixtures clean notebook import-model

setup: ## Python 3.12+ venv: core + API/DB + ONNX Runtime inference (no torch: training runs in Colab)
	@test -n "$(PYTHON_BOOTSTRAP)" || (echo "Python 3.12+ is required" && exit 1)
	$(PYTHON_BOOTSTRAP) -m venv $(VENV)
	$(PY) -m pip install --quiet --upgrade pip
	$(PY) -m pip install --quiet --no-cache-dir -e ".[dev,api,vision]"
	@$(PY) --version
	@du -sh $(VENV)

setup-ocr: ## Optional OCR fallback engine (RapidOCR 3.x, ~60 MB incl. OpenCV headless); enable with VERICLAIM_OCR_ENGINE=rapidocr
	$(PY) -m pip install --quiet -e ".[ocr]"

env: ## Create a local .env with random development secrets (never overwrites, never prints them)
	$(PY) scripts/make_env.py

up: env ## Start PostgreSQL (Docker) and apply migrations
	$(COMPOSE) up -d --wait postgres
	$(MAKE) migrate

migrate: ## Apply database migrations
	$(PY) -m alembic upgrade head

down: ## Stop PostgreSQL (data volume is kept)
	$(COMPOSE) down

api: ## Run the API on http://127.0.0.1:8000 (docs at /docs)
	$(PY) -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000

worker: ## Run the durable job worker
	$(PY) -m app.worker

seed-synthetic: ## Create demo users (passwords printed once, to this terminal only)
	$(PY) -m app.cli seed-users

openapi: ## Export the OpenAPI document to docs/api/openapi.json
	$(PY) -m app.cli export-openapi --out docs/api/openapi.json

verify-fixtures: ## Official starter files must be byte-identical
	shasum -a 256 -c contracts/official-fixtures.sha256

test: verify-fixtures ## Full suite incl. PostgreSQL integration tests (needs `make up`), with coverage
	$(PY) -m pytest --cov=app --cov-report=term-missing:skip-covered

test-offline: verify-fixtures ## M1 suite without Docker (integration tests explicitly skipped)
	VERICLAIM_SKIP_DB=1 $(PY) -m pytest

lint:
	$(PY) -m ruff check backend training

notebook: ## Regenerate the Colab training notebook from training/*.py (a test fails if it is stale)
	$(PY) training/build_notebook.py

import-model: ## Import + validate a Colab bundle on this Mac: make import-model BUNDLE=~/Downloads/<run>.zip
	@test -n "$(BUNDLE)" || (echo "usage: make import-model BUNDLE=path/to/<run>.zip" && exit 2)
	$(PY) training/import_bundle.py "$(BUNDLE)"

demo: ## Run the four official claims offline (M1 CLI); writes results/
	$(PY) -m app.cli run-cases --claims data/synthetic-dataset/claims.json --out results

eval: ## Placeholder: held-out evaluation lands in a later milestone (B-15)
	@echo "eval: not implemented yet (see docs/progress.md, B-15)" && exit 2

clean: ## Remove generated runtime data only (never fixtures, never the database volume)
	rm -rf var .pytest_cache .coverage htmlcov

.PHONY: frontend-setup dev demo-claims
frontend-setup:
	npm --prefix frontend ci

dev: up ## Start the local PostgreSQL, API, worker and frontend stack
	$(PY) scripts/dev_ui.py

demo-claims: ## Submit the official synthetic cases over HTTP once using a local demo account
	$(PY) scripts/demo_claims.py
