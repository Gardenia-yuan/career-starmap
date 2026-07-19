import unittest
from unittest.mock import patch

from rag.models import JobRecord
from rag.rag_pipeline import EvidenceStore, JobDefinitionGenerator, LLMJobDefinitionGenerator


class StubRetriever:
    """不访问 Chroma 的检索桩，记录 search 调用次数。"""

    def __init__(self):
        self.documents = []
        self.search_results = []
        self.search_calls = []

    def add_documents(self, documents):
        self.documents.extend(documents)

    def search(self, query, k=12):
        self.search_calls.append((query, k))
        return self.search_results[:k]


class JobRAGPipelineTests(unittest.TestCase):
    def setUp(self):
        self.rag_1 = JobRecord(
            "jd_rag_1", "知识库工程师",
            "岗位职责：负责构建企业知识库 RAG 检索服务。任职要求：精通 Python、LangChain 和 Milvus，掌握 RAG、向量数据库。",
            "甲公司", provider="平台A", year="2026",
        )
        self.rag_2 = JobRecord(
            "jd_rag_2", "智能应用工程师",
            "岗位要求：熟悉 Python、RAG，具备 FastAPI 开发经验。",
            "乙公司", provider="平台B", year="2026",
        )
        self.unrelated = JobRecord(
            "jd_java", "Java开发工程师",
            "任职要求：精通 Java、Spring Cloud 和 MySQL。",
            "丙公司", provider="平台C", year="2026",
        )
        self.retriever = StubRetriever()
        self.store = EvidenceStore([self.rag_1, self.rag_2, self.unrelated], retriever=self.retriever)
        self.retriever.search_results = [self.rag_1.to_document(), self.rag_2.to_document()]

    def test_extract_skills_covers_catalogued_and_dynamic_terms(self):
        skills = EvidenceStore.extract_skills(self.rag_1)
        self.assertTrue({"Python", "LangChain", "RAG", "向量数据库"}.issubset(skills))
        self.assertTrue(skills["Python"].required)

    def test_dynamic_skill_in_requirement_list_is_retained(self):
        record = JobRecord("jd_list", "算法工程师", "任职要求：\nHaystack\nPython\n工作职责：负责模型服务开发。")
        self.assertIn("Haystack", EvidenceStore.extract_skills(record))

    def test_generate_uses_single_retrieval_result_as_evidence_scope(self):
        requirement = "我们需要构建面向企业知识库的生成式 AI 应用，完成检索、向量库和服务接口开发。"
        definition = JobDefinitionGenerator(self.store).generate(requirement, role_name="企业知识库工程师")
        skills = {item.skill for item in definition.required_skills + definition.bonus_skills}

        self.assertEqual(len(self.retriever.search_calls), 1)
        self.assertIn("Python", skills)
        self.assertIn("RAG", skills)
        self.assertNotIn("Java", skills)
        self.assertEqual(definition.evidence_summary["evidence_ids"], ["jd_rag_1", "jd_rag_2"])
        self.assertIn("未执行二次技能检索", definition.evidence_summary["evidence_scope"])
        self.assertIn("负责构建企业知识库 RAG 检索服务", definition.core_responsibilities[0]["text"])
        self.assertEqual(definition.core_responsibilities[0]["extraction_method"], "jd_sentence_extract")

    def test_generate_from_records_never_calls_retriever(self):
        definition = JobDefinitionGenerator(self.store).generate_from_records(
            "很长的岗位描述", [self.rag_1, self.rag_2], role_name="企业知识库工程师"
        )
        self.assertEqual(self.retriever.search_calls, [])
        self.assertEqual(definition.evidence_summary["evidence_ids"], ["jd_rag_1", "jd_rag_2"])

    def test_confidence_is_calculated_from_the_given_records(self):
        evidence = EvidenceStore.build_skill_evidence([self.rag_1, self.rag_2])
        python = next(item for item in evidence if item.skill == "Python")
        self.assertEqual(python.evidence_ids, ["jd_rag_1", "jd_rag_2"])
        self.assertEqual(python.provider_count, 2)
        self.assertEqual(python.status, "已验证")

    def test_llm_skill_validation_does_not_search_again(self):
        class FakeLLM:
            def generate_response(self, _messages):
                return '{"role_name":"企业知识库工程师","core_responsibilities":[],"required_skills":["Java"],"bonus_skills":[],"typical_scenarios":[]}'

        definition = LLMJobDefinitionGenerator(self.store).generate_with_llm("长岗位描述", FakeLLM())
        java = definition.required_skills[0]
        self.assertEqual(len(self.retriever.search_calls), 1)
        self.assertEqual(java.skill, "Java")
        self.assertEqual(java.evidence_count, 0)
        self.assertEqual(java.status, "待审核")

    def test_llm_agent_claim_keeps_its_own_citation(self):
        class FakeLLM:
            def generate_response(self, _messages):
                return '''{
                  "role_name":"知识库工程师",
                  "required_skills":[{"name":"Python","evidence_ids":["jd_rag_1"]}],
                  "bonus_skills":[],
                  "core_responsibilities":[{"text":"负责构建企业知识库 RAG 检索服务","evidence_ids":["jd_rag_1"]}],
                  "typical_scenarios":[]
                }'''

        definition = LLMJobDefinitionGenerator(self.store).generate_with_llm("长岗位描述", FakeLLM())
        responsibility = definition.core_responsibilities[0]
        self.assertEqual(responsibility["evidence_ids"], ["jd_rag_1"])
        self.assertEqual(responsibility["status"], "已验证")

    def test_llm_skill_verifier_does_not_invoke_rule_skill_extractor(self):
        class TwoAgentLLM:
            def __init__(self):
                self.calls = 0

            def generate_response(self, messages):
                self.calls += 1
                if "技能证据验证智能体" in messages[0].content:
                    return '''{
                      "verifications":[{
                        "name":"Python", "category":"required", "verdict":"supported",
                        "semantic_confidence":0.94,
                        "evidence_ids":["jd_rag_1","jd_rag_2"], "reason":"两条JD均明确列为任职要求"
                      }]
                    }'''
                return '''{
                  "role_name":"知识库工程师",
                  "required_skills":[{"name":"Python","evidence_ids":["jd_rag_1"]}],
                  "bonus_skills":[], "core_responsibilities":[], "typical_scenarios":[]
                }'''

        client = TwoAgentLLM()
        with patch.object(EvidenceStore, "build_skill_evidence", side_effect=AssertionError("规则抽取不应被调用")):
            definition = LLMJobDefinitionGenerator(self.store).generate_with_llm("长岗位描述", client)

        python = definition.required_skills[0]
        self.assertEqual(client.calls, 2)
        self.assertEqual(definition.generation_mode, "llm_double_agent_verified")
        self.assertEqual(python.evidence_ids, ["jd_rag_1", "jd_rag_2"])
        self.assertEqual(python.verifier_verdict, "supported")
        self.assertEqual(python.status, "已验证")
        self.assertIn("未调用规则技能匹配", definition.evidence_summary["evidence_scope"])


if __name__ == "__main__":
    unittest.main()
