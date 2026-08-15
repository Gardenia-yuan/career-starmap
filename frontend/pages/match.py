"""Streamlit page for resume-to-JD matching."""

from __future__ import annotations

import json

import streamlit as st

from frontend.components.job_card import render_job_card
from frontend.components.resume_panel import get_parsed_resume, get_resume_cache_id
from frontend.utils.api_client import match_jobs_from_resume
from frontend.utils.json_import import load_uploaded_json, require_path
from frontend.utils.resume_cache import (
    cache_choice_widget_key,
    load_stage_result,
    save_stage_result,
)

MATCH_RESULT_KEY = "match_result"
MATCH_ROLE_KEY = "job_match_target_role"
MATCH_TOP_K_KEY = "job_match_top_k"


def _init_match_state() -> None:
    """Initialize state that must survive navigation-triggered reruns."""
    st.session_state.setdefault(MATCH_RESULT_KEY, None)
    st.session_state.setdefault(MATCH_ROLE_KEY, "")
    st.session_state.setdefault(MATCH_TOP_K_KEY, 10)


def _render_cached_result() -> None:
    """Render the last successful result, if one exists in this session."""
    result = st.session_state.get(MATCH_RESULT_KEY)
    if not result:
        return

    matches = result.get("matches", [])
    if not matches:
        st.info("未检索到可展示的岗位，请更换简历或调整期望岗位。")
        return

    st.success(
        f"已从 {result.get('total_jds_considered', 0)} 个候选岗位中返回 "
        f"{len(matches)} 个推荐结果。"
    )
    for index, job in enumerate(matches, start=1):
        render_job_card(job, index)
    st.download_button(
        "下载 JSON 结果",
        data=json.dumps(result, ensure_ascii=False, indent=2),
        file_name="job_match_results.json",
        mime="application/json",
    )


def _render_json_import() -> None:
    if not st.session_state.get("json_import_mode", False):
        return
    with st.expander("导入已导出的岗位匹配 JSON", expanded=False):
        imported_file = st.file_uploader(
            "选择岗位匹配 JSON 文件",
            type=["json"],
            key="match_json_result_upload",
        )
        if st.button("导入匹配结果", key="import_match_json", disabled=imported_file is None):
            try:
                result = load_uploaded_json(imported_file)
                matches = require_path(result, "matches")
                if not isinstance(matches, list):
                    raise ValueError("JSON 字段 matches 必须是数组")
                st.session_state[MATCH_RESULT_KEY] = result
                st.success("岗位匹配结果已导入。")
            except (TypeError, ValueError) as exc:
                st.error(f"导入失败：{exc}")


def render_match_page() -> None:
    """Render the job matching page and preserve its session cache."""
    _init_match_state()

    st.title("🎯 岗位智能匹配")
    st.markdown("上传简历，系统将从 JD 库中检索最匹配的岗位。")
    _render_json_import()

    resume = get_parsed_resume()
    if resume is None:
        st.info("请先在侧边栏完成简历解析")
    target_role = st.text_input(
        "期望岗位（可选）",
        placeholder="例如：后端开发工程师",
        key=MATCH_ROLE_KEY,
    )
    top_k = st.slider(
        "推荐岗位数",
        min_value=1,
        max_value=20,
        key=MATCH_TOP_K_KEY,
    )

    cache_id = get_resume_cache_id()
    cache_context = {"target_role": target_role.strip(), "top_k": top_k}
    cached_result = load_stage_result(cache_id, "job_match", cache_context)
    use_cached_result = True
    if cached_result is not None and cache_id is not None:
        st.info("已找到相同期望岗位和推荐数量的岗位匹配缓存。")
        use_cached_result = st.radio(
            "匹配方式",
            ("使用原有结果", "重新生成"),
            horizontal=True,
            key=cache_choice_widget_key(cache_id, "job_match", cache_context),
        ) == "使用原有结果"

    if st.button("开始匹配", type="primary", disabled=resume is None):
        if cached_result is not None and use_cached_result:
            st.session_state[MATCH_RESULT_KEY] = cached_result
            st.success("已使用岗位匹配缓存")
        else:
            with st.spinner("正在根据已解析的简历检索岗位..."):
                try:
                    # Update only after a successful response so a transient
                    # failure cannot erase the previous cached result.
                    result = match_jobs_from_resume(
                        resume,
                        top_k=top_k,
                        target_role=target_role,
                    )
                    st.session_state[MATCH_RESULT_KEY] = result
                    save_stage_result(cache_id, "job_match", cache_context, result)
                    if cache_id:
                        st.success("岗位匹配完成并已缓存")
                except Exception as exc:
                    st.error(f"匹配失败：{exc}")

    _render_cached_result()


__all__ = ["render_match_page"]
