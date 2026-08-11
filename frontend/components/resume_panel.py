"""Global resume upload and parsing panel for the Streamlit frontend."""

from __future__ import annotations

import json
from typing import Any

import streamlit as st

from app.models import ResumeData
from frontend.utils.api_client import parse_resume
from frontend.utils.json_import import load_uploaded_json

RESUME_DATA_KEY = "parsed_resume_data"
RESUME_FILENAME_KEY = "parsed_resume_filename"


def get_parsed_resume() -> dict[str, Any] | None:
    value = st.session_state.get(RESUME_DATA_KEY)
    return value if isinstance(value, dict) else None


def _clear_resume_dependent_results() -> None:
    for key in ("match_result", "gap_analysis_result", "learning_path_result"):
        st.session_state.pop(key, None)


def _store_resume(resume: dict[str, Any], filename: str) -> None:
    _clear_resume_dependent_results()
    st.session_state[RESUME_DATA_KEY] = resume
    st.session_state[RESUME_FILENAME_KEY] = filename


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
                _store_resume(parsed, uploaded_file.name)
                st.success("简历解析完成")
                parsed_resume = parsed
            except Exception as exc:
                st.error(f"简历解析失败：{exc}")

        st.divider()
        imported_json = st.file_uploader(
            "导入简历解析 JSON",
            type=["json"],
            key="global_resume_json_upload",
        )
        if st.button(
            "从 JSON 恢复简历",
            key="restore_global_resume_json",
            disabled=imported_json is None,
        ):
            try:
                payload = load_uploaded_json(imported_json)
                candidate = payload.get("resume")
                if not isinstance(candidate, dict):
                    gap_analysis = payload.get("gap_analysis")
                    if isinstance(gap_analysis, dict):
                        candidate = gap_analysis.get("resume")
                if not isinstance(candidate, dict):
                    candidate = payload
                if not isinstance(candidate, dict):
                    raise ValueError("JSON 中未找到简历对象")
                parsed_model = ResumeData.model_validate(candidate)
                parsed_resume = parsed_model.model_dump(mode="json")
                _store_resume(parsed_resume, "resume_imported.json")
                st.success("简历解析 JSON 已导入")
            except (TypeError, ValueError) as exc:
                st.error(f"简历 JSON 导入失败：{exc}")

        if parsed_resume:
            filename = st.session_state.get(RESUME_FILENAME_KEY, "当前简历")
            st.caption(f"已解析：{filename}")
            st.caption(
                f"技能 {len(parsed_resume.get('technical_skills', []))} 项，"
                f"工作经历 {len(parsed_resume.get('work_experience', []))} 条"
            )
            st.download_button(
                "下载简历解析 JSON",
                data=json.dumps(parsed_resume, ensure_ascii=False, indent=2),
                file_name="resume_parsed.json",
                mime="application/json",
                key="download_parsed_resume_json",
                use_container_width=True,
            )


__all__ = ["RESUME_DATA_KEY", "RESUME_FILENAME_KEY", "get_parsed_resume", "render_global_resume_panel"]
