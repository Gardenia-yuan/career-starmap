.PHONY: install test coverage demo serve compose-check

install:
	uv sync --extra test

test:
	uv run python -m unittest discover -s tests -q

coverage:
	uv run coverage run -m unittest discover -s tests
	uv run coverage report

demo:
	uv run python scripts/run_system_demo.py

serve:
	uv run uvicorn src.platform.api:app --host 127.0.0.1 --port 8080 --reload

compose-check:
	docker compose config --quiet
	docker compose --profile full config --quiet
