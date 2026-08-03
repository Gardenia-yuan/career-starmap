"""Streamlit page for presenting a prerequisite-aware learning path."""

from __future__ import annotations

import json

import streamlit as st

from frontend.utils.api_client import generate_learning_path


def _skill_text(skills: list[str]) -> str:
    return "、".join(skills) if skills else "无"


def render_learning_path_page() -> None:
    """Render the plan generated from the latest in-session gap-analysis result."""
    st.title("学习路径推荐")
    gap_analysis = st.session_state.get("gap_analysis_result")
    if not gap_analysis:
        st.info("请先完成人岗差距分析。")
        return

    role = gap_analysis.get("target_role", "目标岗位")
    st.caption(f"目标岗位：{role}")
    if st.button("生成学习路径", type="primary", key="generate_learning_path"):
        with st.spinner("正在生成学习路径..."):
            try:
                st.session_state["learning_path_result"] = generate_learning_path(gap_analysis)
            except Exception as exc:
                st.error(f"学习路径生成失败：{exc}")

    result = st.session_state.get("learning_path_result")
    if not result:
        return

    profile = result.get("learner_profile", {})
    path = result.get("learning_path", {})
    sessions = path.get("sessions", [])
    metrics = st.columns(3)
    metrics[0].metric("学习阶段", path.get("total_sessions", 0))
    metrics[1].metric("预估时长", f"{path.get('total_estimated_hours', 0)} 小时")
    metrics[2].metric("待提升技能", len(profile.get("missing_skills", [])))

    if profile.get("profile_summary"):
        st.write(profile["profile_summary"])
    if profile.get("learning_strategy"):
        st.caption(profile["learning_strategy"])
    if path.get("overview"):
        st.subheader("路径概览")
        st.write(path["overview"])

    with st.expander("学习起点", expanded=False):
        left, right = st.columns(2)
        left.write(f"已有技能：{_skill_text(profile.get('current_skills', []))}")
        left.write(f"已有优势：{_skill_text(profile.get('existing_strengths', []))}")
        right.write(f"缺失技能：{_skill_text(profile.get('missing_skills', []))}")
        right.write(f"待补前置：{_skill_text(profile.get('prerequisite_skills_to_learn', []))}")

    if not sessions:
        st.success("当前技能已覆盖本次岗位差距，无需新增学习阶段。")
    for index, session in enumerate(sessions, start=1):
        session_id = session.get("session_id", index)
        title = session.get("title", f"阶段 {session_id}")
        with st.expander(f"阶段 {session_id}：{title}", expanded=index == 1):
            top_left, top_right = st.columns([4, 1])
            top_left.write(f"技能：{_skill_text(session.get('skills', []))}")
            top_right.metric("时长", f"{session.get('estimated_hours', 0)} h")
            objectives = session.get("objectives", [])
            if objectives:
                st.markdown("\n".join(f"- {item}" for item in objectives))

            for topic in session.get("topics", []):
                st.subheader(topic.get("name", "未命名技能"))
                if topic.get("description"):
                    st.write(topic["description"])
                resources = topic.get("resources", [])
                if resources:
                    rows = [
                        {
                            "资源": resource.get("title", "未命名资源"),
                            "类型": resource.get("resource_type", ""),
                            "来源": resource.get("provider", ""),
                            "难度": resource.get("difficulty", ""),
                            "参考时长": f"{resource.get('estimated_hours', 0)} h",
                            "链接": resource.get("url", ""),
                        }
                        for resource in resources
                    ]
                    st.dataframe(rows, use_container_width=True, hide_index=True)
                    for resource in resources:
                        url = resource.get("url", "")
                        if url:
                            st.link_button(resource.get("title", "打开资源"), url)

    st.download_button(
        "下载学习路径 JSON",
        data=json.dumps(result, ensure_ascii=False, indent=2),
        file_name="learning_path.json",
        mime="application/json",
    )
