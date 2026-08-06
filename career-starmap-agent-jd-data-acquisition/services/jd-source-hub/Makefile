.PHONY: setup build up down migrate seed demo test coverage lint typecheck logs live-source-test live-boss-test
setup:
	uv sync --all-groups
build:
	docker compose build
up:
	docker compose up -d --build
down:
	docker compose down
migrate:
	uv run alembic upgrade head
seed:
	uv run python scripts/seed_sources.py
demo:
	uv run python scripts/run_demo_collection.py
test:
	uv run pytest -m "not live" -q
coverage:
	uv run pytest -m "not live" --cov=app --cov-report=term-missing
lint:
	uv run ruff check . && uv run ruff format --check .
typecheck:
	uv run mypy app
logs:
	docker compose logs -f api worker scheduler
live-source-test:
	RUN_LIVE_SOURCE_TESTS=true uv run pytest -m live tests/live/test_live_sources.py
live-boss-test:
	RUN_LIVE_BOSS_TESTS=true uv run pytest -m live tests/live/test_live_sources.py
