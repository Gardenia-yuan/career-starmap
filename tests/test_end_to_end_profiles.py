from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from src.pipeline.run_end_to_end import (
    API_FLAGS,
    DEFAULT_PROFILES,
    build_cross_year_smoke_export,
    build_main_command,
    load_json,
)


ROOT = Path(__file__).resolve().parents[1]


class EndToEndProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        config = load_json(DEFAULT_PROFILES)
        self.pipeline_config = ROOT / config["pipeline_config"]
        self.profiles = config["profiles"]

    def command(self, name: str) -> list[str]:
        return build_main_command(
            name,
            self.profiles[name],
            self.pipeline_config,
            ROOT / "input.jsonl",
            ROOT / "outputs" / "test",
            int(self.profiles[name]["max_records"]),
            name == "batch-local",
            False,
        )

    def test_precision_enables_only_position_skill_and_scenario_llm(self) -> None:
        command = self.command("precision")
        self.assertIn(API_FLAGS["position"], command)
        self.assertIn(API_FLAGS["skill"], command)
        self.assertIn(API_FLAGS["scenario"], command)
        self.assertNotIn(API_FLAGS["responsibility"], command)
        self.assertNotIn("--enable-responsibility", command)

    def test_batch_local_is_strictly_zero_llm_and_runs_all_downstream(self) -> None:
        command = self.command("batch-local")
        self.assertFalse(any(flag in command for flag in API_FLAGS.values()))
        self.assertIn("--career-source-export", command)
        for flag in ("--run-skill-trends", "--run-job-heat", "--run-discovery", "--run-evolution"):
            self.assertIn(flag, command)

    def test_smoke_builder_outputs_career_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "jobs.csv"
            raw.write_text(
                "招聘岗位,企业名称,职位描述,招聘发布年份,招聘发布日期\n"
                "MLOps工程师,示例公司,负责模型训练平台部署监控和Python工程化能力建设。,2026,2026-01-02\n",
                encoding="utf-8-sig",
            )
            output = root / "export.jsonl"
            report = build_cross_year_smoke_export([str(raw)], 1, output)
            row = json.loads(output.read_text(encoding="utf-8").strip())
            self.assertEqual(report["rows"], 1)
            self.assertFalse(report["external_requests_made"])
            self.assertEqual(row["candidate"]["fetch_status"], "success")
            self.assertEqual(row["persisted"]["operation"], "persisted")


if __name__ == "__main__":
    unittest.main()
