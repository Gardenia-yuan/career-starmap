"""Streamlit multi-page frontend for resume-JD matching service."""

from __future__ import annotations

import streamlit as st
from frontend.config import config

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

st.sidebar.markdown("---")
st.sidebar.markdown("**PJF Baseline** v0.1.0")
st.sidebar.markdown("多源异构数据驱动岗位和能力图谱匹配系统")

# ── Page routing ──

if page == "岗位匹配":
    st.title("🎯 岗位智能匹配")
    st.markdown("上传简历，系统将从 JD 库中检索最匹配的岗位。")

    uploaded_file = st.file_uploader(
        "上传简历 (PDF / Word)",
        type=["pdf", "docx", "doc"],
    )

    if uploaded_file:
        with st.spinner("正在解析简历..."):
            st.info(f"已接收文件: {uploaded_file.name}")

        if st.button("开始匹配", type="primary"):
            with st.spinner("正在检索匹配岗位..."):
                st.success("匹配完成！以下为 Top-N 推荐岗位（骨架页面，功能待后续 Phase 实现）")

elif page == "人岗差距分析":
    st.title("📊 人岗差距分析")
    st.markdown("上传简历并描述期望岗位，系统将分析能力差距。")

    col1, col2 = st.columns([1, 1])
    with col1:
        uploaded_file = st.file_uploader(
            "上传简历",
            type=["pdf", "docx", "doc"],
            key="gap_resume",
        )
    with col2:
        target_role = st.text_input(
            "期望岗位名称",
            placeholder="例如：NLP算法工程师",
        )

    if uploaded_file and target_role:
        if st.button("分析差距", type="primary"):
            with st.spinner("正在分析能力差距..."):
                st.success("差距分析完成！（骨架页面，功能待后续 Phase 实现）")

elif page == "学习路径":
    st.title("📚 学习路径推荐")
    st.markdown("基于差距分析结果，生成个性化学习路径。")

    if st.button("生成学习路径", type="primary"):
        with st.spinner("正在规划学习路径..."):
            st.success("学习路径生成完成！（骨架页面，功能待后续 Phase 实现）")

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
