"""Plotly polar radar chart for target-role skill gap analysis."""

from __future__ import annotations

import math
from typing import Any

import plotly.graph_objects as go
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


def _polar_series(skill_gaps: list[dict[str, Any]], level_key: str) -> tuple[list[str], list[float]]:
    """Build closed theta/r arrays for one Plotly trace."""
    skills = [str(gap.get("name", "")) for gap in skill_gaps]
    values = [_LEVEL_VALUE.get(str(gap.get(level_key, "")), 0) for gap in skill_gaps]
    return skills + [skills[0]], values + [values[0]]


def render_gap_radar(skill_gaps: list[dict[str, Any]]) -> None:
    """Render required versus current skill levels as a Plotly polar radar chart."""
    if not skill_gaps:
        st.info("暂无可展示的技能差距数据。")
        return

    theta_required, r_required = _polar_series(skill_gaps, "required_level")
    theta_current, r_current = _polar_series(skill_gaps, "current_level")

    fig = go.Figure()
    fig.add_trace(go.Scatterpolar(
        r=r_required,
        theta=theta_required,
        name="岗位要求",
        line=dict(color="#D55E00", width=3),
        marker=dict(size=8, symbol="circle"),
        fill="toself",
        fillcolor="rgba(213, 94, 0, 0.12)",
    ))
    fig.add_trace(go.Scatterpolar(
        r=r_current,
        theta=theta_current,
        name="当前水平",
        line=dict(color="#0072B2", width=3),
        marker=dict(size=8, symbol="circle"),
        fill="toself",
        fillcolor="rgba(0, 114, 178, 0.12)",
    ))

    fig.update_layout(
        title=dict(text="岗位要求与当前能力对比", x=0.5),
        height=450,
        legend=dict(orientation="h", yanchor="bottom", y=-0.25, xanchor="center", x=0.5),
        margin=dict(l=80, r=80, t=50, b=100),
    )
    fig.update_polars(
        radialaxis=dict(
            visible=True,
            range=[0, 3.5],
            tickmode="array",
            tickvals=[0, 1, 2, 3],
            ticktext=["未学", "入门", "中级", "高级"],
            showline=False,
        ),
        angularaxis=dict(
            visible=True,
            showline=False,
        ),
    )

    st.plotly_chart(fig, use_container_width=True)


__all__ = ["build_radar_data", "render_gap_radar"]
