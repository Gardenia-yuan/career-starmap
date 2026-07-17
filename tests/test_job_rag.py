import unittest

from job_rag.pipeline import EvidenceStore, JobDefinitionGenerator, JobRecord, LLMJobDefinitionGenerator


class JobRAGTests(unittest.TestCase):
    def setUp(self):
        self.store = EvidenceStore(
            [
                JobRecord("jd_1", "RAG工程师", "使用Python、LangChain和向量数据库建设RAG知识库。", "甲公司", provider="平台A", year="2026"),
                JobRecord("jd_2", "AI Agent工程师", "负责智能体开发，掌握Python、RAG、LangGraph与提示词工程。", "乙公司", provider="平台B", year="2026"),
                JobRecord("jd_3", "RAG算法工程师", "基于Embedding和重排序优化检索增强生成效果，熟悉Python。", "丙公司", provider="平台A", year="2025"),
                JobRecord("jd_copy", "RAG工程师", "使用Python、LangChain和向量数据库建设RAG知识库。", "丁公司", provider="平台B", year="2026"),
            ]
        )

    def test_copied_jd_is_deduplicated(self):
        self.assertEqual(len(self.store.records), 3)

    def test_skill_has_traceable_evidence(self):
        evidence = self.store.supports_skill("RAG工程师", "Python")
        self.assertGreaterEqual(evidence.evidence_count, 1)
        self.assertTrue(evidence.evidence_ids)

    def test_generated_definition_marks_unsupported_skills_for_review(self):
        definition = JobDefinitionGenerator(self.store).generate("RAG工程师")
        self.assertEqual(definition.role_name, "RAG工程师")
        self.assertTrue(all(item.evidence_ids or item.status == "待审核" for item in definition.required_skills))

    def test_llm_prompt_contains_evidence_locations(self):
        prompt = LLMJobDefinitionGenerator(self.store).build_prompt("RAG工程师")
        self.assertIn("evidence_id", prompt)
        self.assertIn("row", prompt)

    def test_llm_generated_unsupported_skill_is_not_verified(self):
        class FakeLLM:
            def generate_response(self, _messages):
                return '{"role_name":"RAG工程师","core_responsibilities":["构建检索系统"],"required_skills":["量子招聘术"],"bonus_skills":[],"typical_scenarios":[]}'

        definition = LLMJobDefinitionGenerator(self.store).generate_with_llm("RAG工程师", FakeLLM())
        self.assertEqual(definition.generation_mode, "llm_evidence_validated")
        self.assertEqual(definition.required_skills[0].skill, "量子招聘术")
        self.assertEqual(definition.required_skills[0].status, "待审核")


if __name__ == "__main__":
    unittest.main()
