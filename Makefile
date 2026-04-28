# Slack -> Jenkins Agent  ·  one-line commands
# Run from project root.

.PHONY: help install install-dev run cli test lint type-check clean docker-build docker-run

help:
	@echo "Slack -> Jenkins Agent"
	@echo ""
	@echo "Setup:"
	@echo "  make install          Install runtime deps"
	@echo "  make install-dev      Install runtime + dev deps"
	@echo ""
	@echo "Run:"
	@echo "  make run              Start in Slack mode (needs .env)"
	@echo "  make cli              Start in CLI mode (no Slack)"
	@echo ""
	@echo "Quality:"
	@echo "  make test             Run pytest"
	@echo "  make lint             Run ruff"
	@echo "  make type-check       Run mypy"
	@echo "  make check            Lint + type-check + test (all of them)"
	@echo ""
	@echo "Other:"
	@echo "  make clean            Remove build artifacts"
	@echo "  make docker-build     Build Docker image"
	@echo "  make docker-run       Run Docker image with .env"

install:
	pip install -e .

install-dev:
	pip install -e .
	pip install -r requirements-dev.txt

run:
	python -m slack_jenkins_agent

cli:
	python -m slack_jenkins_agent --cli

test:
	pytest

lint:
	ruff check src tests

type-check:
	mypy src

check: lint type-check test

clean:
	rm -rf build dist *.egg-info src/*.egg-info
	rm -rf .pytest_cache .ruff_cache .mypy_cache htmlcov .coverage
	find . -type d -name __pycache__ -exec rm -rf {} +

docker-build:
	docker build -t slack-jenkins-agent:latest .

docker-run:
	docker run --rm --env-file .env -v $$(pwd)/config:/app/config -v $$(pwd)/audit.log:/app/audit.log slack-jenkins-agent:latest
