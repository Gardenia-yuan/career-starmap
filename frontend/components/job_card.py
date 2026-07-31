"""Streamlit component for one JD matching result."""

from __future__ import annotations

from typing import Any

import streamlit as st


def render_job_card(job: dict[str, Any], rank: int) -> None:
    """Render score summary and skill evidence for a ranked JD."""
    score = job.get("match_score", {})
    title = job.get("title") or "未命名岗位"
    company = job.get("company") or "公司未提供"
    city = job.get("city") or "地点未提供"
    overall = float(score.get("overall", 0.0))

    with st.container(border=True):
        info_col, score_col = st.columns([4, 1])
        with info_col:
            st.subheader(f"{rank}. {title}")
            st.caption(f"{company} | {city}")
        with score_col:
            st.metric("综合匹配度", f"{overall:.1f}")

        st.caption(
            # "LLM 语义分 "
            # f"{float(score.get('llm_score', 0.0)):.1f} | "
            "ATS 分 "
            f"{float(score.get('ats_score', 0.0)):.1f} | "
            "混合检索分 "
            f"{float(score.get('hybrid_score', 0.0)):.1f}"
        )

        with st.expander("匹配详情"):
            left, right = st.columns(2)
            overlap = job.get("skill_overlap") or []
            missing = job.get("missing_skills") or []
            with left:
                st.markdown("**已匹配技能**")
                st.write("、".join(overlap) if overlap else "未识别到目录内重合技能")
            with right:
                st.markdown("**待补充技能**")
                st.write("、".join(missing) if missing else "无")
