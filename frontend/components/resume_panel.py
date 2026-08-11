"""Global resume upload and parsing panel for the Streamlit frontend."""

from __future__ import annotations

from typing import Any

import streamlit as st

from frontend.utils.api_client import parse_resume

RESUME_DATA_KEY = "parsed_resume_data"
RESUME_FILENAME_KEY = "parsed_resume_filename"


def get_parsed_resume() -> dict[str, Any] | None:
    value = st.session_state.get(RESUME_DATA_KEY)
    return value if isinstance(value, dict) else None


def _clear_resume_dependent_results() -> None:
    for key in ("match_result", "gap_analysis_result", "learning_path_result"):
        st.session_state.pop(key, None)


def render_global_resume_panel() -> None:
    """Render the single global resume entry point in the sidebar."""
    parsed_resume = get_parsed_resume()
    with st.sidebar.expander("简历解析", expanded=parsed_resume is None):
        uploaded_file = st.file_uploader(
            "上传简历（PDF / Word / Markdown）",
            type=["pdf", "docx", "doc", "md", "markdown"],
            key="global_resume_upload",
        )
        if st.button(
            "解析简历",
            key="parse_global_resume",
            type="primary",
            disabled=uploaded_file is None,
        ):
            try:
                parsed = parse_resume(uploaded_file.getvalue(), uploaded_file.name)
                if not isinstance(parsed, dict):
                    raise ValueError("简历解析接口返回格式无效")
                _clear_resume_dependent_results()
                st.session_state[RESUME_DATA_KEY] = parsed
                st.session_state[RESUME_FILENAME_KEY] = uploaded_file.name
                st.success("简历解析完成")
                parsed_resume = parsed
            except Exception as exc:
                st.error(f"简历解析失败：{exc}")

        if parsed_resume:
            filename = st.session_state.get(RESUME_FILENAME_KEY, "当前简历")
            st.caption(f"已解析：{filename}")
            st.caption(
                f"技能 {len(parsed_resume.get('technical_skills', []))} 项，"
                f"工作经历 {len(parsed_resume.get('work_experience', []))} 条"
            )


__all__ = ["RESUME_DATA_KEY", "RESUME_FILENAME_KEY", "get_parsed_resume", "render_global_resume_panel"]
