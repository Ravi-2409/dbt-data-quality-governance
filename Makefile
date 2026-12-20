# Analytics Engineering, Data Quality and Governance with dbt - task runner.
# Everything runs locally on DuckDB: no cloud account, no server.

SHELL        := /bin/bash
-include .env               # optional overrides (copy .env.example to .env)
PYTHON       ?= python3
DBT_TARGET   ?= dev
DUCKDB_PATH  ?= $(CURDIR)/warehouse/saas.duckdb
DBT          := dbt
DBT_FLAGS    := --project-dir dbt --profiles-dir dbt --target $(DBT_TARGET)

export DUCKDB_PATH DBT_TARGET
export PYTHONPATH := $(CURDIR)/src

.DEFAULT_GOAL := help
.PHONY: help setup data load deps seed build freshness docs docs-serve dq contracts lineage forget \
        run day2 test lint format clean up down

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

setup: ## Install Python dependencies
	$(PYTHON) -m pip install -r requirements.txt -r requirements-dev.txt

data: ## Generate raw CSVs (batch 1 = history, batch 2 = delta of the as-of day = yesterday)
	$(PYTHON) scripts/generate_data.py --batch 1
	$(PYTHON) scripts/generate_data.py --batch 2

load: ## EL step: (re)load batch 1 into the raw schema of DuckDB
	$(PYTHON) -m saas_dq.ingest --batch 1 --reset

deps: ## Install dbt packages (none needed: everything is in-project)
	$(DBT) deps $(DBT_FLAGS)

seed: ## Load reference seeds
	$(DBT) seed $(DBT_FLAGS)

build: ## dbt build = seed + run + snapshot + test, in DAG order
	$(DBT) build $(DBT_FLAGS)

freshness: ## Check source freshness SLAs
	$(DBT) source freshness $(DBT_FLAGS)

docs: ## Generate the dbt docs site (catalog + manifest)
	$(DBT) docs generate $(DBT_FLAGS)

docs-serve: docs ## Serve dbt docs on http://localhost:8080
	$(DBT) docs serve $(DBT_FLAGS) --port 8080

lineage: ## Print upstream/downstream of a model from manifest.json (MODEL=fct_invoices)
	$(PYTHON) scripts/lineage_report.py $(or $(MODEL),fct_invoices)
	$(PYTHON) scripts/lineage_report.py --pii

contracts: ## Lint data-contract YAML files (no database needed)
	$(PYTHON) -m saas_dq validate-contracts contracts

dq: ## Run Python observability checks + data contracts, write observability.dq_results
	$(PYTHON) -m saas_dq run --target $(DBT_TARGET)

forget: ## GDPR erasure demo: make forget ACCOUNT=acc_00042 REQUEST=REQ-123, then make build
	$(PYTHON) -m saas_dq.privacy $(ACCOUNT) --request-id $(REQUEST) --target $(DBT_TARGET)

run: data load seed build freshness docs dq ## Full pipeline from scratch (day 1)

day2: ## Simulate the next day: load the delta, rebuild incrementally, watch checks fire
	$(PYTHON) -m saas_dq.ingest --batch 2
	$(DBT) build $(DBT_FLAGS)
	-$(PYTHON) -m saas_dq run --target $(DBT_TARGET)
	@echo "Expected: schema_change WARN (app_version added) and null-rate drift FAIL (platform)."

test: ## Run Python unit tests
	$(PYTHON) -m pytest -q

lint: ## Lint Python (ruff) and SQL (sqlfluff)
	ruff check src scripts tests
	ruff format --check src scripts tests
	sqlfluff lint dbt/models dbt/tests/singular dbt/analyses

format: ## Auto-format Python and SQL
	ruff format src scripts tests
	ruff check --fix src scripts tests
	sqlfluff fix dbt/models dbt/tests/singular dbt/analyses

clean: ## Remove generated data, the warehouse and dbt artifacts
	rm -rf data warehouse dbt/target dbt/logs dbt/dbt_packages logs .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

up: ## Run the whole pipeline inside Docker
	docker compose up --build

down: ## Stop and remove the Docker container
	docker compose down
