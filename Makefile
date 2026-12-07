.PHONY: install lint test metrics mutate-core gate-example judge-example demo-orchestrator install-hooks

install:
	uv sync

lint:
	uv run ruff check src tests scripts
	uv run mypy src tests scripts

test:
	uv run pytest tests --cov=src/app --cov=src/gateflow --cov-report=term-missing

metrics:
	uv run gateflow metrics

mutate-core:
	uv run gateflow metrics --zone core --mutate --targets src/app/core

gate-example:
	uv run pytest tests/app/test_refund_policy.py --junitxml=.gateflow/junit.xml
	uv run gateflow gate all --slug example-refund-policy --junit .gateflow/junit.xml

judge-example:
	uv run gateflow judge design --slug example-refund-policy --judge mock

demo-orchestrator:
	uv run gateflow run demo-feature --track feature --zone core --runner mock --judge mock

install-hooks:
	git config core.hooksPath .githooks
