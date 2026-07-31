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

    form_col, preference_col = st.columns([3, 2])
    with form_col:
        uploaded_file = st.file_uploader(
            "上传简历 (PDF / Word)",
            type=["pdf", "docx", "doc"],
        )
    with preference_col:
        target_role = st.text_input(
            "期望岗位（可选）",
            placeholder="例如：后端开发工程师",
        )
        top_k = st.slider("推荐岗位数", min_value=1, max_value=20, value=10)

    if st.button("开始匹配", type="primary", disabled=uploaded_file is None):
        if uploaded_file is None:
            st.warning("请先上传简历。")
        else:
            from frontend.utils.api_client import match_jobs

            with st.spinner("正在解析简历并检索岗位..."):
                try:
                    st.session_state["match_result"] = match_jobs(
                        uploaded_file.getvalue(),
                        uploaded_file.name,
                        top_k=top_k,
                        target_role=target_role,
                    )
                except Exception as exc:
                    st.error(f"匹配失败：{exc}")

    result = st.session_state.get("match_result")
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
