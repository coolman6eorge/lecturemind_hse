export PYTHONPATH := src
export PATH := $(CURDIR)/.venv/bin:$(PATH)
BASE_URL ?= http://127.0.0.1:8080
export BASE_URL
include Makefile.infra
include deploy/Makefile.ai
include deploy/Makefile.cd
.PHONY: smoke demo docs-check typecheck lint test integration ci contract
demo:
	.venv/bin/python scripts/demo_ru.py $(if $(filter 1,$(SHOW_CALENDAR)),--show-calendar)
smoke:
	.venv/bin/python scripts/smoke.py
contract:
	.venv/bin/python scripts/contract.py
docs-check:
	.venv/bin/python scripts/check_docs.py
	.venv/bin/python scripts/contract.py --check
typecheck:
	.venv/bin/mypy src
	npm --prefix web run typecheck
lint:
	.venv/bin/ruff format --check src tests scripts migrations
	.venv/bin/ruff check src tests scripts migrations
	npm --prefix web run lint
	.venv/bin/python scripts/complexity.py
test integration:
	mkdir -p artifacts
	.venv/bin/alembic upgrade head
	LM_DEMO=1 .venv/bin/pytest -q --cov=lecturemind --cov-report=term --cov-report=json:artifacts/python.json --cov-report=xml:artifacts/python.xml --cov-report=html:artifacts/html --junitxml=artifacts/junit.xml
	npm --prefix web test
	.venv/bin/python scripts/coverage_gate.py
models:
	.venv/bin/python scripts/models.py
check: lint typecheck docs-check test
security: secrets
	.venv/bin/python scripts/audit.py
ci: check security up smoke e2e
eval-ai:
	.venv/bin/python -m evaluations.run
e2e:
	.venv/bin/python scripts/browser.py
record-demo:
	.venv/bin/python scripts/browser.py --full --record
load-test:
	.venv/bin/python scripts/load_test.py

.PHONY: check models security eval-ai e2e record-demo load-test recovery-test defense acceptance evidence
defense:
	.venv/bin/python docs/defense/pitch.py
recovery-test:
	.venv/bin/python scripts/recovery_test.py
acceptance:
	.venv/bin/python scripts/acceptance.py
evidence:
	.venv/bin/python scripts/evidence.py

.PHONY: e2e-ru
e2e-ru:
	.venv/bin/python scripts/browser_ru.py $(if $(filter 1,$(RECORD)),--record,)
