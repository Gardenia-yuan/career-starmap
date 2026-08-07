#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from discovery.apply_definition_collision_guardrail import apply_guardrail  # noqa: E402
from discovery.consolidate_role_definitions import consolidate  # noqa: E402


class CandidateGuardrailTests(unittest.TestCase):
    def test_existing_position_alias_collision_is_downgraded(self) -> None:
        decisions = [{
            "candidate_id": "C1",
            "classification": "潜在独立岗位候选",
            "reason": "语义初判",
        }]
        definitions = [{"candidate_id": "C1", "proposed_job_name": "大模型算法工程师"}]
        guarded, collisions = apply_guardrail(
            decisions,
            definitions,
            {"大模型算法工程师": "算法工程师"},
        )
        self.assertEqual(guarded[0]["classification"], "既有岗位能力更新")
        self.assertEqual(collisions[0]["existing_standard_job"], "算法工程师")

    def test_v16_standards_schema_loads_aliases(self) -> None:
        from discovery.apply_definition_collision_guardrail import position_aliases

        dictionary = {
            "standards": [{
                "standard_position_name": "AI应用开发工程师",
                "aliases": ["AI智能体开发工程师", "Agent开发工程师"],
            }]
        }
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "positions.json"
            path.write_text(json.dumps(dictionary, ensure_ascii=False), encoding="utf-8")
            aliases = position_aliases(path)
        self.assertEqual(aliases["ai智能体开发工程师"], "AI应用开发工程师")

    def test_unrelated_new_name_is_not_downgraded(self) -> None:
        decisions = [{"candidate_id": "C1", "classification": "潜在独立岗位候选"}]
        definitions = [{"candidate_id": "C1", "proposed_job_name": "推理优化工程师"}]
        guarded, collisions = apply_guardrail(decisions, definitions, {"算法工程师": "算法工程师"})
        self.assertEqual(guarded[0]["classification"], "潜在独立岗位候选")
        self.assertEqual(collisions, [])

    def test_overlapping_inference_candidates_form_one_role_family(self) -> None:
        def row(candidate_id: str, name: str, skills: list[str], support: int) -> dict:
            return {
                "candidate_id": candidate_id,
                "proposed_job_name": name,
                "required_skills": [{"skill": value, "evidence_ids": ["E1"]} for value in skills],
                "window_support": {"support_jd_count": support},
                "overall_score": 0.8,
            }

        rows = [
            row("C1", "大模型推理优化工程师", ["vLLM", "推理优化", "LoRA"], 60),
            row("C2", "AI推理优化工程师", ["TensorRT", "推理优化", "LoRA"], 100),
            row("C3", "智能制造系统工程师", ["MES", "ERP", "PLC"], 80),
        ]
        families, report = consolidate(rows)
        self.assertEqual(len(families), 2)
        self.assertEqual(report["merged_cluster_count"], 1)
        merged = next(row for row in families if row["candidate_cluster_count"] == 2)
        self.assertEqual(merged["merged_candidate_ids"], ["C1", "C2"])
        self.assertEqual(merged["candidate_id"], "C2")


if __name__ == "__main__":
    unittest.main()
