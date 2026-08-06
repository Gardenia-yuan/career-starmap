"""Tests for radar chart data derived from skill gap responses."""

from __future__ import annotations

from frontend.components.gap_chart import build_radar_data


def test_build_radar_data_creates_two_closed_outlines() -> None:
    outlines, labels = build_radar_data(
        [
            {
                "name": "Python",
                "required_level": "advanced",
                "current_level": "intermediate",
            },
            {
                "name": "Docker",
                "required_level": "intermediate",
                "current_level": "unlearned",
            },
        ]
    )

    assert len(labels) == 2
    assert len(outlines) == 6
    required = [item for item in outlines if item["series"] == "岗位要求"]
    current = [item for item in outlines if item["series"] == "当前水平"]
    assert required[0]["value"] == 3
    assert current[0]["value"] == 2
    assert current[1]["value"] == 0
    assert required[0]["x"] == required[-1]["x"]
    assert required[0]["y"] == required[-1]["y"]


def test_build_radar_data_handles_empty_gaps() -> None:
    assert build_radar_data([]) == ([], [])
