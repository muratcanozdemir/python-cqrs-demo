.PHONY: install mongo mongo-down test lint format e2e run down build clean

install:
	uv sync

mongo:
	scripts/mongo.sh up

mongo-down:
	scripts/mongo.sh down

# needs `make mongo`
test:
	uv run pytest

lint:
	uv run ruff check
	uv run ruff format --check
	uv run mypy
	uv run mypy --check-untyped-defs tests

format:
	uv run ruff check --fix
	uv run ruff format

e2e:
	scripts/e2e.sh

run:
	docker compose up -d --build --wait

down:
	docker compose down

build:
	uv build

clean:
	rm -rf build dist .pytest_cache .ruff_cache .mypy_cache .coverage
