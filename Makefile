.PHONY: up down data train eval test lint loadtest demo

PYTHON ?= pipelines/.venv/bin/python
ifeq ($(OS),Windows_NT)
	PYTHON := pipelines/.venv/Scripts/python.exe
endif

up:
	docker compose up -d

down:
	docker compose down

data:
	$(PYTHON) -m heatcheck_ml.ingest --raw-dir data/raw --out-dir data/curated --profile-out data/curated/profile.json

train:
	$(PYTHON) -m heatcheck_ml.evaluate --n-trials 8

eval:
	$(PYTHON) -m heatcheck_ml.check_regression --baseline metrics/baseline.json

test:
	$(PYTHON) -m pytest pipelines/tests ml-service/tests
	cd core-api && ./gradlew test
	cd web && npm test

lint:
	$(PYTHON) -m ruff check pipelines ml-service
	$(PYTHON) -m ruff format --check pipelines ml-service
	$(PYTHON) -m mypy --config-file pipelines/pyproject.toml pipelines/src ml-service/src
	cd core-api && ./gradlew spotlessCheck
	cd web && npm run lint

loadtest:
	@echo "k6 load tests will be implemented in Phase 7."

demo:
	@echo "End-to-end demo script will be implemented in Phase 8."
