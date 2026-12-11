TEST_DB ?= postgresql+asyncpg://router:router@localhost:5432/router_test

.PHONY: setup dev web-dev db-test test cov migrate rev build-web up down logs

setup:
	uv sync
	npm ci --prefix web

dev:
	uv run uvicorn app.main:app --reload --port 8000

web-dev:
	npm run dev --prefix web

db-test:
	docker compose up -d --wait db
	echo "SELECT 'CREATE DATABASE router_test' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'router_test') \gexec" | \
		docker compose exec -T db psql -v ON_ERROR_STOP=1 -U router postgres

test:
	DATABASE_URL=$(TEST_DB) uv run pytest

cov:
	DATABASE_URL=$(TEST_DB) uv run pytest --cov=app --cov-fail-under=85

migrate:
	uv run alembic upgrade head

rev:
	uv run alembic revision --autogenerate

build-web:
	npm run build --prefix web

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f
