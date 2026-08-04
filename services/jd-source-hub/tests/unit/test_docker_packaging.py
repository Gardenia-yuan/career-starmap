from pathlib import Path


def test_docker_context_cannot_overwrite_container_virtualenv() -> None:
    root = Path(__file__).resolve().parents[2]
    ignored = (root / ".dockerignore").read_text().splitlines()
    dockerfile = (root / "Dockerfile").read_text()

    assert ".venv" in ignored
    assert ".env" in ignored
    assert "UV_PROJECT_ENVIRONMENT=/opt/venv" in dockerfile
    assert "uv run --no-sync playwright install" in dockerfile
