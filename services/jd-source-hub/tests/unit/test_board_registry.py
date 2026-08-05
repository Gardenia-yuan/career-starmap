from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.config.board_registry import BoardRegistry


def _write_registry(tmp_path: Path, boards: list[dict]) -> Path:
    path = tmp_path / "boards.yaml"
    path.write_text(
        yaml.safe_dump({"schema_version": "1.0", "boards": boards}, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def _board(index: int, ats: str = "lever") -> dict:
    return {
        "source_name": f"board_{index}",
        "company": f"Company {index}",
        "ats": ats,
        "board": f"company-{index}",
        "region": "global",
        "enabled": True,
        "crawl_interval_seconds": 86400,
        "rate_limit_per_minute": 30,
        "max_concurrency": 2,
        "max_targets_per_run": 5000,
    }


def test_registry_supports_one_hundred_boards_and_builds_official_urls(tmp_path: Path) -> None:
    registry = BoardRegistry.load(
        _write_registry(tmp_path, [_board(index) for index in range(100)])
    )

    assert len(registry.boards) == 100
    source = registry.boards[7].to_source_dict()
    assert source["base_url"] == "https://api.lever.co/v0/postings/company-7"
    assert source["config"]["company"] == "Company 7"


def test_registry_accepts_a_verified_ashby_identifier_with_a_dot(tmp_path: Path) -> None:
    board = {**_board(1, ats="ashby"), "board": "mecka.ai"}

    registry = BoardRegistry.load(_write_registry(tmp_path, [board]))

    assert registry.boards[0].api_url().endswith("/mecka.ai")


@pytest.mark.parametrize(
    "boards",
    [
        [_board(1), _board(1)],
        [_board(1, ats="workday")],
        [{**_board(1), "board": "../../unsafe"}],
    ],
)
def test_registry_rejects_ambiguous_or_unsafe_definitions(
    tmp_path: Path, boards: list[dict]
) -> None:
    with pytest.raises((ValueError, ValidationError)):
        BoardRegistry.load(_write_registry(tmp_path, boards))
