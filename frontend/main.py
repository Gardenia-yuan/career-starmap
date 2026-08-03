"""Streamlit multi-page frontend for resume-JD matching service."""

from __future__ import annotations

import streamlit as st
from frontend.config import config

MATCH_RESULT_KEY = "match_result"
MATCH_FILE_KEY = "job_match_resume_upload"
MATCH_ROLE_KEY = "job_match_target_role"
MATCH_TOP_K_KEY = "job_match_top_k"


def _init_match_state() -> None:
    """Initialize stable session state for the job-match page.

    Streamlit reruns this script whenever the sidebar selection changes.  The
    session state itself survives those reruns, so keeping the result and the
    widget values under explicit, stable keys lets the matching page restore
    exactly what the user saw before navigating away.
    """
    st.session_state.setdefault(MATCH_RESULT_KEY, None)
    st.session_state.setdefault(MATCH_ROLE_KEY, "")
    st.session_state.setdefault(MATCH_TOP_K_KEY, 10)


st.set_page_config(
    page_title=config.page_title,
    page_icon=config.page_icon,
    layout=config.layout,
)

_init_match_state()

# ── Sidebar navigation ──

st.sidebar.title("导航")
page = st.sidebar.radio(
    "选择功能",
    ["岗位匹配", "人岗差距分析", "学习路径", "能力图谱"],
    index=0,
)

st.sidebar.markdown("---")
st.sidebar.markdown("**PJF Baseline** v0.1.0")
st.sidebar.markdown("多源异构数据驱动岗位和能力图谱匹配系统")

# ── Page routing ──

if page == "岗位匹配":
    st.title("🎯 岗位智能匹配")
    st.markdown("上传简历，系统将从 JD 库中检索最匹配的岗位。")

    form_col, preference_col = st.columns([3, 2])
    with form_col:
        uploaded_file = st.file_uploader(
            "上传简历 (PDF / Word)",
            type=["pdf", "docx", "doc"],
            key=MATCH_FILE_KEY,
        )
    with preference_col:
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

    if st.button("开始匹配", type="primary", disabled=uploaded_file is None):
        if uploaded_file is None:
            st.warning("请先上传简历。")
        else:
            from frontend.utils.api_client import match_jobs

            with st.spinner("正在解析简历并检索岗位..."):
                try:
                    # Only replace the previous result after a successful API
                    # response.  A transient failure therefore cannot erase
                    # the result that should be restored after navigation.
                    result = match_jobs(
                        uploaded_file.getvalue(),
                        uploaded_file.name,
                        top_k=top_k,
                        target_role=target_role,
                    )
                    st.session_state[MATCH_RESULT_KEY] = result
                except Exception as exc:
                    st.error(f"匹配失败：{exc}")

    result = st.session_state.get(MATCH_RESULT_KEY)
    if result:
        matches = result.get("matches", [])
        if not matches:
            st.info("未检索到可展示的岗位，请更换简历或调整期望岗位。")
        else:
            from frontend.components.job_card import render_job_card
            import json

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

elif page == "人岗差距分析":
    from frontend.pages.gap_analysis import render_gap_analysis_page

    render_gap_analysis_page()

elif page == "学习路径":
    from frontend.pages.learning_path import render_learning_path_page

    render_learning_path_page()

elif page == "能力图谱":
    st.title("🔗 新一代信息技术岗位能力图谱")
    st.markdown("展示领域内岗位的技能要求，颗粒度到技能点级别。")

    tech_stack = st.selectbox(
        "选择技术栈",
        ["全部", "人工智能", "大数据", "智能系统", "物联网"],
    )

    st.info("图谱可视化功能将在 Phase 6 实现。当前展示骨架页面。")

else:
    st.warning("请从侧边栏选择一个功能。")
