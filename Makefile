# Common tasks. Run `make help` for the list.

.DEFAULT_GOAL := help
.PHONY: help install lint format types test test-ts bench openapi check up down logs

help: ## Show this help
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

install: ## Create .venv with every package in editable mode
	uv sync --all-packages --all-extras

lint: ## Lint Python and check formatting
	uv run ruff check .
	uv run ruff format --check .

format: ## Format Python and apply safe lint fixes
	uv run ruff format .
	uv run ruff check --fix .

types: ## Type-check the engine, the server and the SDK
	uv run mypy

test: ## Run the Python test suites
	uv run pytest -q

test-ts: ## Build, lint and test the TypeScript SDK
	cd packages/typescript && pnpm install --frozen-lockfile && pnpm lint && pnpm typecheck && pnpm test

bench: ## Grade the recorded answers again and rebuild the ontologies, without a key
	cd benchmarks && uv run pytest -q && uv run anchor-bench score && uv run anchor-bench rebuild

openapi: ## Regenerate docs/openapi.json from the server
	uv run anchor-server openapi --out docs/openapi.json

check: lint types test ## Everything CI runs for Python

up: ## Start the local stack
	docker compose up -d --build --wait

down: ## Stop the local stack, keeping its data
	docker compose down

logs: ## Follow the API logs
	docker compose logs -f api
