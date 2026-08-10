"""Streamlit page for presenting a prerequisite-aware learning path."""

from __future__ import annotations

import json

import streamlit as st

from frontend.utils.api_client import generate_learning_path
from frontend.utils.json_import import load_uploaded_json, require_path


def _skill_text(skills: list[str]) -> str:
    return "、".join(skills) if skills else "无"


def _render_skill_features(features: dict) -> None:
    """Render the compact skill profile before the resource list."""
    st.caption("技能特征")
    if features.get("brief"):
        st.write(features["brief"])

    value_proposition = features.get("value_proposition", "")
    use_cases = features.get("use_cases", [])
    core_topics = features.get("core_topics", [])
    value_column, use_case_column = st.columns(2)
    with value_column:
        if value_proposition:
            st.markdown("**价值定位**")
            st.write(value_proposition)
    with use_case_column:
        if use_cases:
            st.markdown("**典型应用**")
            st.write("、".join(use_cases))

    if core_topics:
        st.markdown("**核心知识点**")
        st.write("、".join(core_topics))

    st.divider()
    st.caption("学习资源")


def _render_json_import() -> None:
    if not st.session_state.get("json_import_mode", False):
        return
    with st.expander("导入已导出的学习路径 JSON", expanded=False):
        imported_file = st.file_uploader(
            "选择学习路径 JSON 文件",
            type=["json"],
            key="learning_json_result_upload",
        )
        if st.button("导入学习路径", key="import_learning_json", disabled=imported_file is None):
            try:
                result = load_uploaded_json(imported_file)
                # The frontend normally exports LearningPathResponse. Accept
                # a bare LearningPath too, so an exported path is renderable
                # even when no gap-analysis context is available.
                if "learning_path" not in result and "sessions" in result:
                    result = {
                        "learner_profile": {},
                        "learning_path": result,
                    }
                learning_path = require_path(result, "learning_path")
                if not isinstance(learning_path, dict):
                    raise ValueError("JSON 字段 learning_path 必须是对象")
                profile = result.get("learner_profile", {})
                if not isinstance(profile, dict):
                    raise ValueError("JSON 字段 learner_profile 必须是对象")
                gap_analysis = result.get("gap_analysis")
                if gap_analysis is not None and not isinstance(gap_analysis, dict):
                    raise ValueError("JSON 字段 gap_analysis 必须是对象")
                st.session_state["learning_path_result"] = result
                if gap_analysis is not None:
                    st.session_state["gap_analysis_result"] = gap_analysis
                st.success("学习路径结果已导入。")
            except (TypeError, ValueError) as exc:
                st.error(f"导入失败：{exc}")


def render_learning_path_page() -> None:
    """Render the plan generated from the latest in-session gap-analysis result."""
    st.title("学习路径推荐")
    _render_json_import()
    gap_analysis = st.session_state.get("gap_analysis_result")
    result = st.session_state.get("learning_path_result")
    if not gap_analysis and not result:
        st.info("请先完成人岗差距分析。")
        return

    if gap_analysis:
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
                features = topic.get("features") or {}
                if isinstance(features, dict) and any(features.values()):
                    _render_skill_features(features)
                    features = {}
                if False:  # The feature layout is handled by _render_skill_features above.
                    st.caption("技能特征")
                    if features.get("brief"):
                        st.write(features["brief"])
                    feature_left, feature_right = st.columns(2)
                    target_roles = []
                    value_proposition = features.get("value_proposition", "")
                    use_cases = features.get("use_cases", [])
                    core_topics = features.get("core_topics", [])
                    with feature_left:
                        if target_roles:
                            st.markdown("**适用岗位**")
                            st.write("、".join(target_roles))
                        if use_cases:
                            st.markdown("**典型应用**")
                            st.write("、".join(use_cases))
                    with feature_right:
                        if value_proposition:
                            st.markdown("**价值定位**")
                            st.write(value_proposition)
                        if core_topics:
                            st.markdown("**核心知识点**")
                            st.write("、".join(core_topics))
                    st.divider()
                    st.caption("学习资源")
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
