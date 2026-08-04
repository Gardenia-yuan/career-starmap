.PHONY: install test coverage demo submission-evidence competition-demo verify serve compose-check

install:
	uv sync --extra test

test:
	uv run python -m unittest discover -s tests -q

coverage:
	uv run coverage run -m unittest discover -s tests
	uv run coverage report

demo:
	uv run python scripts/run_system_demo.py

submission-evidence:
	uv run python scripts/build_submission_evidence.py

competition-demo:
	uv run python scripts/export_competition_demo.py

verify: test coverage compose-check submission-evidence competition-demo

serve:
	uv run uvicorn src.platform.api:app --host 127.0.0.1 --port 8080 --reload

compose-check:
	docker compose config --quiet
	docker compose --profile full config --quiet
