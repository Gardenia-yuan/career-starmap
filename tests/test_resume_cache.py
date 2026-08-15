"""Tests for the persistent resume-scoped frontend cache."""

from __future__ import annotations

from pathlib import Path

from frontend.utils import resume_cache


def test_resume_cache_is_content_based_and_context_specific(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(resume_cache, "_CACHE_ROOT", tmp_path)
    source = b"resume source"
    cache_id = resume_cache.register_resume_source(source, "candidate.md")

    resume = {"name": "Candidate", "technical_skills": ["Python"]}
    resume_cache.save_parsed_resume(cache_id, resume)
    assert resume_cache.load_parsed_resume(cache_id) == resume
    assert (tmp_path / cache_id / "resume_original.md").read_bytes() == source

    context = {"target_role": "后端开发工程师", "top_k": 10}
    result = {"matches": [{"title": "示例岗位"}]}
    resume_cache.save_stage_result(cache_id, "job_match", context, result)

    assert resume_cache.load_stage_result(cache_id, "job_match", context) == result
    assert resume_cache.load_stage_result(
        cache_id,
        "job_match",
        {"target_role": "数据工程师", "top_k": 10},
    ) is None
