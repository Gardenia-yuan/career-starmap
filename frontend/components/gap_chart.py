"""Altair radar chart for target-role skill gap analysis."""

from __future__ import annotations

import math
from typing import Any

import altair as alt
import streamlit as st

_LEVEL_VALUE = {
    "unlearned": 0,
    "beginner": 1,
    "intermediate": 2,
    "advanced": 3,
}


def build_radar_data(skill_gaps: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build closed polar outlines and label positions for the radar chart."""
    if not skill_gaps:
        return [], []

    outlines: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []
    total = len(skill_gaps)
    for index, gap in enumerate(skill_gaps):
        angle = 2 * math.pi * index / total - math.pi / 2
        labels.append(
            {
                "skill": str(gap.get("name", "")),
                "x": round(3.55 * math.cos(angle), 4),
                "y": round(3.55 * math.sin(angle), 4),
            }
        )
        for series, level_key in (("岗位要求", "required_level"), ("当前水平", "current_level")):
            value = _LEVEL_VALUE.get(str(gap.get(level_key, "")), 0)
            outlines.append(
                {
                    "series": series,
                    "skill": str(gap.get("name", "")),
                    "value": value,
                    "x": round(value * math.cos(angle), 4),
                    "y": round(value * math.sin(angle), 4),
                }
            )

    for series in ("岗位要求", "当前水平"):
        first = next(item for item in outlines if item["series"] == series)
        outlines.append({**first, "skill": ""})
    return outlines, labels


def render_gap_radar(skill_gaps: list[dict[str, Any]]) -> None:
    """Render required versus current skill levels as an Altair radar chart."""
    outlines, labels = build_radar_data(skill_gaps)
    if not outlines:
        st.info("暂无可展示的技能差距数据。")
        return

    scale = alt.Scale(domain=[-3.9, 3.9], nice=False)
    base = alt.Chart(outlines).encode(
        x=alt.X("x:Q", axis=None, scale=scale),
        y=alt.Y("y:Q", axis=None, scale=scale),
        color=alt.Color(
            "series:N",
            scale=alt.Scale(domain=["岗位要求", "当前水平"], range=["#D55E00", "#0072B2"]),
            title=None,
        ),
        tooltip=[
            alt.Tooltip("series:N", title="维度"),
            alt.Tooltip("skill:N", title="技能"),
            alt.Tooltip("value:Q", title="等级"),
        ],
    )
    outlines_chart = base.mark_line(strokeWidth=3).encode(detail="series:N")
    points_chart = base.mark_point(size=70, filled=True).encode(detail="series:N")
    label_chart = alt.Chart(labels).mark_text(fontSize=12).encode(
        x=alt.X("x:Q", axis=None, scale=scale),
        y=alt.Y("y:Q", axis=None, scale=scale),
        text="skill:N",
    )
    chart = (
        alt.layer(outlines_chart, points_chart, label_chart)
        .properties(height=450, title="岗位要求与当前能力对比")
        .configure_view(strokeWidth=0)
    )
    st.altair_chart(chart, use_container_width=True)


__all__ = ["build_radar_data", "render_gap_radar"]
