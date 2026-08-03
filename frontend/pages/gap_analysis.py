"""Streamlit page for resume-to-role skill gap analysis."""

from __future__ import annotations

import json

import streamlit as st

from frontend.components.gap_chart import render_gap_radar
from frontend.utils.api_client import analyze_gap


def render_gap_analysis_page() -> None:
    """Render upload controls, a skill radar chart, and gap detail table."""
    st.title("人岗差距分析")
    st.caption("上传简历并选择目标岗位，查看岗位能力要求与当前能力的差距。")

    upload_col, role_col = st.columns([3, 2])
    with upload_col:
        uploaded_file = st.file_uploader(
            "上传简历",
            type=["pdf", "docx", "doc"],
            key="gap_resume",
        )
    with role_col:
        target_role = st.text_input(
            "期望岗位名称",
            placeholder="例如：NLP 算法工程师",
            key="gap_target_role",
        )

    with st.expander("补充目标岗位描述（可选）"):
        target_job_description = st.text_area(
            "岗位描述",
            placeholder="粘贴明确的岗位职责和任职要求，可提高分析针对性。",
            height=150,
            key="gap_target_jd",
        )

    can_analyze = uploaded_file is not None and bool(target_role.strip())
    if st.button("分析差距", type="primary", disabled=not can_analyze):
        with st.spinner("正在解析简历、检索岗位要求并分析能力差距..."):
            try:
                st.session_state["gap_analysis_result"] = analyze_gap(
                    uploaded_file.getvalue(),
                    uploaded_file.name,
                    target_role=target_role,
                    target_job_description=target_job_description,
                )
                st.session_state.pop("learning_path_result", None)
            except Exception as exc:
                st.error(f"差距分析失败：{exc}")

    result = st.session_state.get("gap_analysis_result")
    if not result:
        return

    gaps = result.get("skill_gaps", {}).get("skill_gaps", [])
    gap_count = sum(1 for item in gaps if item.get("is_gap"))
    metric_a, metric_b, metric_c = st.columns(3)
    metric_a.metric("总体匹配率", f"{float(result.get('overall_match_rate', 0.0)):.1f}%")
    metric_b.metric("岗位核心技能", len(gaps))
    metric_c.metric("待提升技能", gap_count)

    render_gap_radar(gaps)

    rows = [
        {
            "技能": item.get("name", ""),
            "岗位要求": item.get("required_level", ""),
            "当前水平": item.get("current_level", ""),
            "是否差距": "是" if item.get("is_gap") else "否",
            "判断依据": item.get("reason", ""),
            "置信度": item.get("level_confidence", ""),
        }
        for item in gaps
    ]
    st.subheader("技能差距详情")
    st.dataframe(rows, use_container_width=True, hide_index=True)
    st.download_button(
        "下载差距分析 JSON",
        data=json.dumps(result, ensure_ascii=False, indent=2),
        file_name="skill_gap_analysis.json",
        mime="application/json",
    )
