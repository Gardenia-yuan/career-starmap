from pathlib import Path


def test_docker_context_cannot_overwrite_container_virtualenv() -> None:
    root = Path(__file__).resolve().parents[2]
    ignored = (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")

    assert ".venv" in ignored
    assert ".env" in ignored
    assert "UV_PROJECT_ENVIRONMENT=/opt/venv" in dockerfile
    assert "uv run --no-sync playwright install" in dockerfile


def test_scale_configuration_is_packaged_and_documented_in_example_env() -> None:
    root = Path(__file__).resolve().parents[2]
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    env_keys = {
        line.split("=", 1)[0]
        for line in (root / ".env.example").read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("#") and "=" in line
    }

    assert "COPY . ." in dockerfile
    assert (root / "configs" / "jd_boards.yaml").is_file()
    assert (root / "configs" / "job_families.yaml").is_file()
    assert {
        "JD_BOARD_REGISTRY_PATH",
        "JOB_FAMILY_CATALOG_PATH",
        "UPLOAD_CHUNK_SIZE",
        "CURRENT_RECENT_DAYS",
    } <= env_keys


def test_runtime_commands_never_resolve_or_install_dependencies() -> None:
    root = Path(__file__).resolve().parents[2]
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")

    assert 'CMD ["uv", "run", "--no-sync", "uvicorn"' in dockerfile
    assert "uv run --no-sync alembic upgrade head" in compose
    assert "uv run --no-sync python -m scripts.seed_sources" in compose
    assert '["uv", "run", "--no-sync", "celery"' in compose
