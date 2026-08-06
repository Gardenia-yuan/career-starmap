from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.config import Settings
from app.models import DataSource
from scripts.seed_sources import build_managed_sources, seed_sources


def _write_boards(path: Path, *, enabled: bool = True, limit: int = 5000) -> None:
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": "1.0",
                "boards": [
                    {
                        "source_name": "test_lever_public",
                        "company": "Test Robotics",
                        "ats": "lever",
                        "board": "test-robotics",
                        "region": "CN",
                        "enabled": enabled,
                        "crawl_interval_seconds": 86400,
                        "rate_limit_per_minute": 20,
                        "max_concurrency": 2,
                        "max_targets_per_run": limit,
                    }
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )


async def test_registry_seed_is_idempotent_updates_managed_and_preserves_user_source(
    session, tmp_path: Path
) -> None:
    registry_path = tmp_path / "boards.yaml"
    _write_boards(registry_path)
    settings = Settings(
        _env_file=None,
        enable_public_sources=True,
        enable_trend_sources=False,
        jd_board_registry_path=registry_path,
    )
    session.add(
        DataSource(
            source_name="user_source",
            display_name="User source",
            source_type="api",
            adapter_name="generic_job_posting",
            enabled=True,
        )
    )
    await session.flush()

    await seed_sources(session, build_managed_sources(settings))
    await seed_sources(session, build_managed_sources(settings))
    rows = list((await session.scalars(select(DataSource))).all())
    assert sum(row.source_name == "test_lever_public" for row in rows) == 1

    _write_boards(registry_path, enabled=False, limit=321)
    await seed_sources(session, build_managed_sources(settings))

    managed = await session.scalar(
        select(DataSource).where(DataSource.source_name == "test_lever_public")
    )
    user = await session.scalar(select(DataSource).where(DataSource.source_name == "user_source"))
    assert managed is not None
    assert managed.enabled is False
    assert managed.config["max_targets_per_run"] == 321
    assert user is not None and user.enabled is True
