import unittest
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

from rag.models import JobRecord
from src.integration.rag_adapter import normalized_jd_to_rag_record


class IntegrationModelTests(unittest.TestCase):
    def test_root_adapter_output_constructs_native_job_record(self):
        adapted = normalized_jd_to_rag_record(
            {
                "jd_id": "jd_3",
                "year": 2026,
                "raw_job_title": "知识库研发",
                "standard_job_name": "RAG工程师",
                "cleaned_description": "负责企业知识库检索服务",
                "normalized_skills": [
                    {"skill_id": "s1", "standard_name": "RAG", "confidence": 0.9}
                ],
                "lineage": {
                    "schema_version": "1.0",
                    "raw_job_id": "raw_1",
                    "raw_job_version_id": "rawv_2",
                    "normalized_jd_id": "jd_3",
                    "evidence_id": "jd_3",
                    "graph_job_key": "job:jd_3",
                },
            }
        )

        record = JobRecord(**adapted)

        self.assertEqual(record.evidence_id, "jd_3")
        self.assertEqual(record.lineage["raw_job_version_id"], "rawv_2")

    def test_job_record_preserves_lineage_through_document_roundtrip(self):
        lineage = {
            "raw_job_id": "raw_1",
            "raw_job_version_id": "rawv_2",
            "normalized_jd_id": "jd_3",
            "evidence_id": "jd_3",
            "graph_job_key": "job:jd_3",
        }
        record = JobRecord(
            evidence_id="jd_3",
            title="RAG工程师",
            description="负责企业知识库检索服务",
            lineage=lineage,
        )

        restored = JobRecord.from_document(
            record.to_document().metadata,
            page_content=record.text,
        )

        self.assertEqual(record.to_dict()["lineage"], lineage)
        self.assertEqual(restored.lineage, lineage)
        self.assertEqual(restored.evidence_id, "jd_3")


if __name__ == "__main__":
    unittest.main()
