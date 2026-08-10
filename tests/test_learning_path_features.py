from __future__ import annotations

from app.agents.learning_path_scheduler import LearningPathScheduler


def test_topic_contains_skill_features_and_preserves_case_distinct_skills() -> None:
    scheduler = LearningPathScheduler()
    python_topic = scheduler._topic_for("Python")
    soc_topic = scheduler._topic_for("SOC")
    soc_chip_topic = scheduler._topic_for("SoC")

    assert python_topic.features is not None
    assert python_topic.features.brief
    assert python_topic.features.core_topics
    assert soc_topic.features is not None
    assert soc_chip_topic.features is not None
    assert soc_topic.features.brief != soc_chip_topic.features.brief

    payload = python_topic.model_dump()
    assert payload["features"]["brief"] == python_topic.features.brief
    assert "target_roles" not in payload["features"]
    assert "evidence" not in payload["features"]
    assert payload["resources"]
