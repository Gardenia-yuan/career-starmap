from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.acquisition.career_source_adapter import (
    adapt_file,
    cross_source_risk_signals,
    merge_exact_cross_source,
    merge_near_cross_source_duplicates,
)
from src.analytics.job_ability_evolution import extract_evidence
from src.discovery.new_job_discovery import evidence_for_candidate
from src.pipeline.jd_structured_main import DEFAULT_CONFIG, MainPipeline


ROOT = Path(__file__).resolve().parents[1]


def envelope(
    source: str,
    raw_job_id: str,
    version_id: str,
    version_number: int,
    content_hash: str,
    status: str = "success",
) -> dict:
    return {
        "schema_version": "1.0",
        "candidate": {
            "schema_version": "1.0",
            "source_name": source,
            "source_type": "api",
            "source_job_id": f"source-{raw_job_id}",
            "source_url": f"https://example.test/{version_id}",
            "fetched_at": f"2026-08-0{version_number}T00:00:00+00:00",
            "fetch_batch_id": "batch-1",
            "adapter_version": "1.0",
            "fetch_status": status,
            "title_raw": "MLOps工程师",
            "company_raw": "示例企业",
            "publish_time_raw": "2026-08-01T00:00:00+00:00",
            "full_text": "负责模型训练平台、部署监控、模型生命周期和Python工程化。",
            "raw_payload_uri": f"s3://raw/{version_id}.json",
            "identity_hash": f"identity-{raw_job_id}",
            "content_hash": content_hash,
            "missing_fields": [],
            "fetch_warnings": [],
        },
        "persisted": {
            "raw_job_id": raw_job_id,
            "version_id": version_id,
            "version_number": version_number,
            "operation": "persisted",
        },
    }


class CareerSourceAdapterTests(unittest.TestCase):
    def test_latest_version_and_cross_source_exact_dedup(self) -> None:
        rows = [
            envelope("source-a", "job-a", "v1", 1, "hash-old"),
            envelope("source-a", "job-a", "v2", 2, "hash-current"),
            envelope("source-b", "job-b", "v3", 1, "hash-current"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "export.jsonl"
            source.write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                encoding="utf-8",
            )
            report = adapt_file(source, root / "adapted", max_records=3)
            output = [
                json.loads(line)
                for line in Path(report["output"]).read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(report["latest_version_rows"], 2)
            self.assertEqual(report["output_rows"], 1)
            self.assertEqual(output[0]["source_count"], 2)
            self.assertEqual(output[0]["content_hash"], "hash-current")
            self.assertEqual(len(output[0]["source_provenance"]), 2)
            self.assertTrue(output[0]["collection_quality"]["cross_source_validated"])
            self.assertEqual(report["cross_source_validated_rows"], 1)

    def test_near_duplicate_cross_source_confirmation_is_conservative(self) -> None:
        rows = []
        for source, jd_id, text in (
            ("source-a", "a", "负责模型部署、监控和模型生命周期管理。"),
            ("source-b", "b", "负责模型部署，监控和模型生命周期管理"),
        ):
            rows.append({
                "jd_id": jd_id,
                "company": "示例企业",
                "raw_job_title": "MLOps工程师",
                "location": "上海",
                "jd_text": text,
                "source_provenance": [{"source_name": source, "version_id": jd_id}],
                "source_count": 1,
                "collection_quality": {"fetch_warnings": []},
            })
        merged, comparisons = merge_near_cross_source_duplicates(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(len(comparisons), 1)
        self.assertEqual(merged[0]["source_names"], ["source-a", "source-b"])
        self.assertEqual(
            merged[0]["collection_quality"]["cross_source_confirmation_kind"],
            "near_content",
        )

    def test_near_duplicate_does_not_merge_different_companies(self) -> None:
        base = {
            "raw_job_title": "MLOps工程师",
            "location": "上海",
            "jd_text": "负责模型部署、监控和模型生命周期管理。",
            "source_count": 1,
            "collection_quality": {"fetch_warnings": []},
        }
        rows = [
            {**base, "jd_id": "a", "company": "企业甲", "source_provenance": [{"source_name": "source-a"}]},
            {**base, "jd_id": "b", "company": "企业乙", "source_provenance": [{"source_name": "source-b"}]},
        ]
        merged, comparisons = merge_near_cross_source_duplicates(rows)
        self.assertEqual(len(merged), 2)
        self.assertEqual(comparisons, [])

    def test_exact_copied_text_does_not_merge_different_companies(self) -> None:
        rows = [
            {
                "jd_id": key,
                "company": company,
                "raw_job_title": "MLOps工程师",
                "location": "上海",
                "jd_text": "负责模型部署和监控。",
                "content_hash": "same-content",
                "source_provenance": [{"source_name": source}],
            }
            for key, company, source in (
                ("a", "企业甲", "source-a"),
                ("b", "企业乙", "source-b"),
            )
        ]
        self.assertEqual(len(merge_exact_cross_source(rows)), 2)
        signals = cross_source_risk_signals(rows)
        self.assertEqual(signals[0]["signal_type"], "cross_company_copy_risk")

    def test_conflicting_cross_source_locations_go_to_review(self) -> None:
        rows = [
            {
                "jd_id": key,
                "company": "示例企业",
                "raw_job_title": "MLOps工程师",
                "location": location,
                "jd_text": text,
                "source_provenance": [{"source_name": source}],
            }
            for key, location, text, source in (
                ("a", "上海", "负责模型部署。", "source-a"),
                ("b", "北京", "负责模型监控。", "source-b"),
            )
        ]
        signals = cross_source_risk_signals(rows)
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0]["signal_type"], "cross_source_location_conflict")

    def test_partial_record_goes_to_review_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "export.json"
            source.write_text(json.dumps(envelope("source-a", "job-a", "v1", 1, "hash", "partial")), encoding="utf-8")
            report = adapt_file(source, root / "adapted", max_records=3)
            self.assertEqual(report["output_rows"], 0)
            self.assertEqual(report["partial_rows"], 1)
            self.assertEqual(report["rejected_rows"], 1)

    def test_main_pipeline_preserves_acquisition_provenance(self) -> None:
        pipeline = MainPipeline(DEFAULT_CONFIG)
        row = pipeline.transform({
            "jd_id": "version-1",
            "year": 2026,
            "title": "MLOps工程师",
            "description": "负责模型训练平台、部署监控、模型生命周期和Python工程化。",
            "company": "示例企业",
            "content_hash": "hash-1",
            "source_version_id": "version-1",
            "source_count": 1,
            "source_provenance": [{"source_name": "source-a", "source_url": "https://example.test/1"}],
        }, 1)
        self.assertEqual(row["source_version_id"], "version-1")
        self.assertEqual(row["source_provenance"][0]["source_name"], "source-a")
        self.assertEqual(row["company"], "示例企业")

    def test_discovery_and_evolution_evidence_keep_sources(self) -> None:
        record = {
            "jd_id": "version-1", "year": 2026, "raw_job_title": "MLOps工程师",
            "source_version_id": "version-1", "content_hash": "hash-1",
            "publish_time": "2026-08-01", "fetched_at": "2026-08-02",
            "source_provenance": [{"source_name": "source-a", "source_url": "https://example.test/1"}],
            "normalized_skills": [{
                "skill_id": "SKILL_1", "standard_name": "MLOps", "evidence": "负责MLOps平台", "confidence": 0.95,
            }],
            "normalized_responsibilities": [],
        }
        discovery = evidence_for_candidate("C1", [record], ["SKILL_1"], [])
        evolution = extract_evidence([record], "技能", "SKILL_1")
        self.assertEqual(discovery[0]["source_names"], ["source-a"])
        self.assertEqual(evolution[0]["source_version_id"], "version-1")

    def test_main_cli_accepts_career_export_without_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "career_export.jsonl"
            source.write_text(
                json.dumps(envelope("source-a", "job-a", "v1", 1, "hash-1"), ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            output = root / "main"
            subprocess.run([
                sys.executable,
                str(ROOT / "src" / "pipeline" / "jd_structured_main.py"),
                "--input", str(source),
                "--output-dir", str(output),
                "--max-records", "1",
                "--career-source-export",
            ], cwd=ROOT, check=True, capture_output=True, text=True)
            manifest = json.loads((output / "run_manifest.json").read_text(encoding="utf-8"))
            structured = json.loads((output / "structured_jds.jsonl").read_text(encoding="utf-8").strip())
            self.assertEqual(manifest["rows_processed"], 1)
            self.assertFalse(manifest["api_called"])
            self.assertFalse(manifest["acquisition"]["external_requests_made"])
            self.assertEqual(structured["source_version_id"], "v1")


if __name__ == "__main__":
    unittest.main()
