"""Streamlit multi-page frontend for resume-JD matching service."""

from __future__ import annotations

import streamlit as st
from frontend.config import config
from frontend.components.resume_panel import render_global_resume_panel

st.set_page_config(
    page_title=config.page_title,
    page_icon=config.page_icon,
    layout=config.layout,
)

# ── Sidebar navigation ──

st.sidebar.title("导航")
page = st.sidebar.radio(
    "选择功能",
    ["岗位匹配", "人岗差距分析", "学习路径", "能力图谱"],
    index=0,
)

st.sidebar.checkbox(
    "启用 JSON 结果导入",
    value=False,
    key="json_import_mode",
)

render_global_resume_panel()

st.sidebar.markdown("---")
st.sidebar.markdown("**PJF Baseline** v0.1.0")
st.sidebar.markdown("多源异构数据驱动岗位和能力图谱匹配系统")

# ── Page routing ──

if page == "岗位匹配":
    from frontend.pages.match import render_match_page

    render_match_page()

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
