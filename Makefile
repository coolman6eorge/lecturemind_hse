export PYTHONPATH := src
export PATH := $(CURDIR)/.venv/bin:$(PATH)
BASE_URL ?= http://127.0.0.1:8080
export BASE_URL
include Makefile.infra
.PHONY: smoke demo docs-check typecheck lint test integration ci contract
smoke demo:
	.venv/bin/python scripts/smoke.py
contract:
	.venv/bin/python scripts/contract.py
docs-check:
	.venv/bin/python scripts/check_docs.py
	.venv/bin/python scripts/contract.py --check
typecheck:
	.venv/bin/mypy src
lint:
	.venv/bin/ruff format --check src tests scripts migrations
	.venv/bin/ruff check src tests scripts migrations
test integration:
	mkdir -p artifacts
	.venv/bin/alembic upgrade head
	LM_DEMO=1 .venv/bin/pytest -q --cov=lecturemind --cov-report=term --cov-report=json:artifacts/python.json --cov-report=xml:artifacts/python.xml --cov-report=html:artifacts/html --junitxml=artifacts/junit.xml
ci: lint typecheck docs-check test secrets up smoke
models:
	.venv/bin/python scripts/models.py
