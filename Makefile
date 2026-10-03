# Thin wrappers over the Python CLI (works with GNU make; on Windows without make, run the python commands directly).
PY ?= .venv/Scripts/python
ifeq ($(OS),Windows_NT)
else
PY = .venv/bin/python
endif

.PHONY: install seed-demo seed-eval verify-seed test lint serve web eval eval-heldout

install:
	python -m venv .venv && $(PY) -m pip install -e ".[dev]" && cd apps/web && npm install

seed-demo:   ## reset and seed fictional store records and the Maya demo
	$(PY) -m casework.cli seed-demo

seed-eval:   ## generate the 48-case eval set from the fixed seed
	$(PY) -m casework.cli seed-eval

verify-seed: ## FKs, totals, policy intervals, labels, no PII
	$(PY) -m casework.cli verify-seed && $(PY) -m casework.cli seed-eval >/dev/null && $(PY) -m casework.cli verify-seed --labels --database-url sqlite:///data/eval/eval_fixtures.db

test:
	$(PY) -m pytest && cd apps/web && npm test

lint:
	$(PY) -m ruff check src tests && cd apps/web && npx tsc --noEmit

serve:
	$(PY) -m casework.cli serve

web:
	cd apps/web && npm run dev

eval:        ## offline, keyless, dev split, all variants
	$(PY) -m casework.cli eval --variant all --split dev

eval-heldout: ## final held-out run: freeze prompts/graph first
	$(PY) -m casework.cli eval --variant all --split heldout
