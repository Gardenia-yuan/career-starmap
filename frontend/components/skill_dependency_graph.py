"""Pyvis visualization for prerequisite-aware learning paths."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components
from pyvis.network import Network


@st.cache_data(show_spinner=False)
def _load_dependency_relations(path: str) -> list[tuple[str, str]]:
    """Load prerequisite -> dependent edges from the evidence JSON."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    relations = payload.get("relations", [])
    if not isinstance(relations, list):
        return []
    edges: list[tuple[str, str]] = []
    for relation in relations:
        if not isinstance(relation, dict):
            continue
        prerequisite = relation.get("prerequisite")
        dependent = relation.get("dependent")
        if isinstance(prerequisite, str) and isinstance(dependent, str):
            if prerequisite.strip() and dependent.strip():
                edges.append((prerequisite.strip(), dependent.strip()))
    return list(dict.fromkeys(edges))


def _ancestor_skills(
    seeds: set[str], prerequisite_map: dict[str, list[str]]
) -> set[str]:
    """Return seeds plus all recursively reachable prerequisites."""
    result = set(seeds)
    pending = list(seeds)
    while pending:
        dependent = pending.pop()
        for prerequisite in prerequisite_map.get(dependent.casefold(), []):
            if prerequisite.casefold() not in {skill.casefold() for skill in result}:
                result.add(prerequisite)
                pending.append(prerequisite)
    return result


def _build_network(profile: dict[str, Any], path: dict[str, Any], edges: list[tuple[str, str]]) -> Network:
    sessions = path.get("sessions", [])
    path_skills = {
        topic.get("name")
        for session in sessions
        if isinstance(session, dict)
        for topic in session.get("topics", [])
        if isinstance(topic, dict) and isinstance(topic.get("name"), str)
    }
    current_skills = {
        str(skill).strip() for skill in profile.get("current_skills", []) if str(skill).strip()
    }
    missing_skills = {
        str(skill).strip() for skill in profile.get("missing_skills", []) if str(skill).strip()
    }
    prerequisite_map: dict[str, list[str]] = {}
    for prerequisite, dependent in edges:
        prerequisite_map.setdefault(dependent.casefold(), []).append(prerequisite)

    # Include implicit prerequisites so a mastered PyTorch can color Python as
    # existing when TensorFlow is the visible target.
    graph_skills = _ancestor_skills(path_skills, prerequisite_map)
    known_skills = _ancestor_skills(current_skills, prerequisite_map)
    graph_keys = {skill.casefold() for skill in graph_skills}
    relevant_edges = [
        (prerequisite, dependent)
        for prerequisite, dependent in edges
        if prerequisite.casefold() in graph_keys and dependent.casefold() in graph_keys
    ]
    topic_by_skill = {
        topic.get("name"): topic
        for session in sessions
        if isinstance(session, dict)
        for topic in session.get("topics", [])
        if isinstance(topic, dict) and isinstance(topic.get("name"), str)
    }
    current_keys = {skill.casefold() for skill in known_skills}
    missing_keys = {skill.casefold() for skill in missing_skills}

    network = Network(
        height="640px",
        width="100%",
        directed=True,
        bgcolor="#ffffff",
        font_color="#1f2937",
        cdn_resources="in_line",
    )
    colors = {"existing": "#22c55e", "missing": "#ef4444", "unlearned": "#f59e0b"}
    status_labels = {"existing": "已有技能", "missing": "缺失/待提升技能", "unlearned": "未学习前置技能"}
    for skill in sorted(graph_skills, key=str.casefold):
        key = skill.casefold()
        status = "missing" if key in missing_keys else "existing" if key in current_keys else "unlearned"
        topic = topic_by_skill.get(skill, {})
        hours = max(0.0, float(topic.get("estimated_minutes", 0)) / 60)
        size = 18 if status == "existing" else 18 + min(42, max(4, hours * 2.5))
        features = topic.get("features") or {}
        brief = features.get("brief", "") if isinstance(features, dict) else ""
        tooltip = f"<b>{html.escape(skill)}</b><br>状态：{status_labels[status]}<br>预计学习：{hours:g} 小时"
        if brief:
            tooltip += f"<br>{html.escape(str(brief))}"
        network.add_node(
            skill,
            label=skill,
            title=tooltip,
            size=size,
            color=colors[status],
            borderWidth=2,
            shape="dot",
        )

    canonical_names = {skill.casefold(): skill for skill in graph_skills}
    for prerequisite, dependent in relevant_edges:
        source = canonical_names.get(prerequisite.casefold())
        target = canonical_names.get(dependent.casefold())
        if source and target and source != target:
            network.add_edge(source, target, arrows="to", color="#94a3b8")
    network.set_options(
        """
        {"nodes":{"font":{"size":16},"scaling":{"min":18,"max":60}},
         "edges":{"smooth":{"type":"cubicBezier"},"arrows":{"to":{"enabled":true,"scaleFactor":0.7}}},
         "physics":{"enabled":true,"barnesHut":{"gravitationalConstant":-2600,"centralGravity":0.15,"springLength":150,"springConstant":0.04,"damping":0.18}},
         "interaction":{"hover":true,"navigationButtons":true,"keyboard":true}}
        """
    )
    return network


def render_skill_dependency_graph(profile: dict[str, Any], path: dict[str, Any], dependency_path: Path) -> None:
    """Render the learning-path dependency graph in Streamlit."""
    sessions = path.get("sessions", [])
    has_topics = any(
        isinstance(session, dict) and any(isinstance(topic, dict) for topic in session.get("topics", []))
        for session in sessions
    )
    if not has_topics:
        return
    try:
        edges = _load_dependency_relations(str(dependency_path))
        network = _build_network(profile, path, edges)
    except (OSError, ValueError, TypeError) as exc:
        st.warning(f"无法加载技能依赖数据：{exc}")
        return

    st.subheader("技能依赖图")
    st.caption("箭头表示前置技能到目标技能的学习依赖；节点大小表示预计学习时长。")
    st.markdown(
        "<span style='color:#22c55e'>● 已有技能</span>&nbsp;&nbsp;"
        "<span style='color:#ef4444'>● 缺失/待提升技能</span>&nbsp;&nbsp;"
        "<span style='color:#f59e0b'>● 未学习前置技能</span>",
        unsafe_allow_html=True,
    )
    components.html(network.generate_html(), height=660, scrolling=True)


__all__ = ["render_skill_dependency_graph"]
