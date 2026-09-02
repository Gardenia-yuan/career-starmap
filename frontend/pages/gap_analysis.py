"""Streamlit page for resume-to-role skill gap analysis."""

from __future__ import annotations

import json

import streamlit as st

from frontend.components.gap_chart import render_gap_radar
from frontend.components.resume_panel import get_parsed_resume, get_resume_cache_id
from frontend.utils.api_client import analyze_gap_from_resume
from frontend.utils.json_import import load_uploaded_json, require_path
from frontend.utils.resume_cache import (
    cache_choice_widget_key,
    load_stage_result,
    save_stage_result,
)


GAP_RESULT_KEY = "gap_analysis_result"


def _render_json_import() -> None:
    if not st.session_state.get("json_import_mode", False):
        return
    with st.expander("导入已导出的差距分析 JSON", expanded=False):
        imported_file = st.file_uploader(
            "选择差距分析 JSON 文件",
            type=["json"],
            key="gap_json_result_upload",
        )
        if st.button("导入差距分析", key="import_gap_json", disabled=imported_file is None):
            try:
                result = load_uploaded_json(imported_file)
                gaps = require_path(result, "skill_gaps", "skill_gaps")
                if not isinstance(gaps, list):
                    raise ValueError("JSON 字段 skill_gaps.skill_gaps 必须是数组")
                st.session_state[GAP_RESULT_KEY] = result
                st.session_state.pop("learning_path_result", None)
                st.success("差距分析结果已导入。")
            except (TypeError, ValueError) as exc:
                st.error(f"导入失败：{exc}")


def _render_gap_result(result: dict) -> None:
    """Render both online and imported gap-analysis responses."""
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


def render_gap_analysis_page() -> None:
    """Render upload controls, a skill radar chart, and gap detail table."""
    st.title("人岗差距分析")
    st.caption("上传简历并选择目标岗位，查看岗位能力要求与当前能力的差距。")
    _render_json_import()

    resume = get_parsed_resume()
    if resume is None:
        st.info("请先在侧边栏完成简历解析")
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

    can_analyze = resume is not None and bool(target_role.strip())
    cache_id = get_resume_cache_id()
    cache_context = {
        "target_role": target_role.strip(),
        "target_job_description": target_job_description.strip(),
    }
    cached_result = load_stage_result(cache_id, "gap_analysis", cache_context)
    use_cached_result = True
    if cached_result is not None and cache_id is not None:
        st.info("已找到相同目标岗位和岗位描述的差距分析缓存。")
        use_cached_result = st.radio(
            "分析方式",
            ("使用原有结果", "重新生成"),
            horizontal=True,
            key=cache_choice_widget_key(cache_id, "gap_analysis", cache_context),
        ) == "使用原有结果"
    if st.button("分析差距", type="primary", disabled=not can_analyze):
        if cached_result is not None and use_cached_result:
            st.session_state[GAP_RESULT_KEY] = cached_result
            st.session_state.pop("learning_path_result", None)
            st.success("已使用差距分析缓存")
        else:
            with st.spinner("正在根据已解析的简历分析能力差距..."):
                try:
                    result = analyze_gap_from_resume(
                        resume,
                        target_role=target_role,
                        target_job_description=target_job_description,
                    )
                    st.session_state[GAP_RESULT_KEY] = result
                    st.session_state.pop("learning_path_result", None)
                    save_stage_result(cache_id, "gap_analysis", cache_context, result)
                    if cache_id:
                        st.success("差距分析完成并已缓存")
                except Exception as exc:
                    st.error(f"差距分析失败：{exc}")

    result = st.session_state.get(GAP_RESULT_KEY)
    if not result:
        return
    _render_gap_result(result)
