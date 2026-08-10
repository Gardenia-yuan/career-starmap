"""Tests for Phase 5 learner profiles and rule-grounded learning paths."""

from __future__ import annotations

from app.agents.learning_path_scheduler import LearningPathScheduler
from app.models import Confidence, LevelCurrent, LevelRequired, ResumeData, SkillGap
from app.services.learning_planner import LearningPlanner


def gap(
    name: str,
    *,
    is_gap: bool = True,
    current: LevelCurrent = LevelCurrent.unlearned,
    required: LevelRequired = LevelRequired.intermediate,
) -> SkillGap:
    return SkillGap(
        name=name,
        is_gap=is_gap,
        current_level=current,
        required_level=required,
        reason="test evidence",
        level_confidence=Confidence.high,
    )


def test_profile_uses_resume_and_gap_facts() -> None:
    planner = LearningPlanner(use_llm=False)
    profile = planner.build_learner_profile(
        ResumeData(summary="Python developer", technical_skills=["Python", "Linux基础"]),
        "云原生工程师",
        [
            gap("Python", is_gap=False, current=LevelCurrent.intermediate),
            gap("Docker"),
            gap("Kubernetes", required=LevelRequired.advanced),
        ],
    )

    assert profile.target_role == "云原生工程师"
    assert profile.current_skills == ["Python", "Linux基础"]
    assert profile.missing_skills == ["Docker", "Kubernetes"]
    assert profile.existing_strengths == ["Python"]
    assert profile.prerequisite_skills_to_learn == []


def test_scheduler_expands_prerequisites_and_topologically_orders_them() -> None:
    scheduler = LearningPathScheduler()
    route = scheduler._topological_route(["Kubernetes"], set())

    assert route.index("Linux基础") < route.index("Docker") < route.index("Kubernetes")


def test_current_skills_stop_prerequisite_expansion() -> None:
    scheduler = LearningPathScheduler()
    route = scheduler._topological_route(["Kubernetes"], {"Linux基础"})

    assert route == ["Docker", "Kubernetes"]


def test_mastered_skill_implies_its_prerequisites() -> None:
    scheduler = LearningPathScheduler()

    route = scheduler._topological_route(["TensorFlow"], {"PyTorch"})

    assert route == ["TensorFlow"]


def test_profile_current_skills_are_scanned_from_resume_source_text() -> None:
    planner = LearningPlanner(use_llm=False)
    profile = planner.build_learner_profile(
        ResumeData(raw_text="项目使用 python3 和 PyTorch 完成模型训练。", technical_skills=[]),
        "机器学习工程师",
        [],
    )

    assert profile.current_skills == ["Python", "PyTorch"]


def test_rule_path_groups_topics_and_binds_resources() -> None:
    planner = LearningPlanner(use_llm=False)
    result = planner.plan(
        ResumeData(technical_skills=["Python"]),
        "后端工程师",
        [gap("Django")],
    )

    path = result.learning_path
    assert path.goal_role == "后端工程师"
    assert path.total_sessions >= 1
    assert any(topic.name == "Django" for session in path.sessions for topic in session.topics)
    assert all(session.title == "" for session in path.sessions)
    assert all(session.objectives == [] for session in path.sessions)
    django_topic = next(topic for session in path.sessions for topic in session.topics if topic.name == "Django")
    assert django_topic.resources[0].url.startswith("https://docs.djangoproject.com/")
    assert path.total_estimated_hours == sum(item.estimated_hours for item in path.sessions)


def test_unknown_skill_has_search_resource_fallback() -> None:
    planner = LearningPlanner(use_llm=False)
    result = planner.plan(ResumeData(), "算法工程师", [gap("图神经网络")])

    topic = result.learning_path.sessions[0].topics[0]
    assert topic.name == "图神经网络"
    assert topic.resources[0].resource_type == "检索建议"
    assert "www.baidu.com/s?wd=" in topic.resources[0].url


class NarrativeAgent:
    def invoke(self, input_dict, task_prompt):
        assert "用户画像" in task_prompt
        assert input_dict["learner_profile_json"]
        return {
            "profile_summary": "已有 Python 基础，可按后端能力链逐步补齐。",
            "learning_strategy": "每个阶段完成一个可运行的小项目并复盘。",
            "path_overview": "先掌握服务开发基础，再完成框架实践。",
            "sessions": [
                {
                    "session_id": 1,
                    "title": "服务开发基础",
                    "objectives": ["完成一个可调用的后端服务"],
                    "topic_descriptions": {"Django": "通过项目练习模型、路由和接口。"},
                }
            ],
        }


def test_llm_enrichment_changes_only_narrative_fields() -> None:
    scheduler = LearningPathScheduler(agent=NarrativeAgent())
    planner = LearningPlanner(scheduler=scheduler, use_llm=True)
    result = planner.plan(ResumeData(technical_skills=["Python"]), "后端工程师", [gap("Django")])

    path = result.learning_path
    assert result.learner_profile.profile_summary.startswith("已有 Python")
    assert path.overview.startswith("先掌握")
    assert path.sessions[0].title == "服务开发基础"
    assert path.sessions[0].topics[0].name == "Django"
    assert path.sessions[0].topics[0].resources[0].url.startswith("https://docs.djangoproject.com/")


class FailingAgent:
    def invoke(self, input_dict, task_prompt):
        raise RuntimeError("model unavailable")


def test_llm_failure_falls_back_to_rule_path() -> None:
    planner = LearningPlanner(scheduler=LearningPathScheduler(agent=FailingAgent()), use_llm=True)
    result = planner.plan(ResumeData(technical_skills=["Python"]), "后端工程师", [gap("Django")])

    assert result.learner_profile.profile_summary == ""
    assert result.learning_path.sessions[0].topics[0].name == "Django"
