import asyncio
from typing import List, Optional
from langchain_core.messages import HumanMessage, SystemMessage
from retriever.hybrid_retriever import HybridRetriever
from generate.llm_client import LLMClient
from .models import JobRecord, SkillEvidence, JobDefinition
from .config import SKILL_PATTERNS, ROLE_SKILLS, ROLE_QUERY_ALIASES

DEFAULT_SYSTEM_PROMPT = """你是一个专业的问答助手。请根据提供的上下文内容来回答用户的问题。
如果上下文中没有相关信息，请诚实地告诉用户你不知道，不要胡乱猜测。
保持回答专业、简洁、准确。"""

DEFAULT_USER_TEMPLATE = """上下文信息如下：
---------------------
{context}
---------------------
请根据以上上下文信息回答问题：{question}
"""

# 可选：补充行业自定义词，提升招聘JD分词精度
CUSTOM_WORDS = [
    "RAG", "大模型", "LLM", "LangChain", "向量数据库", "微调", "多模态",
    "知识图谱", "智能体", "Agent", "Qdrant", "Milvus", "Embedding"
]
# for word in CUSTOM_WORDS:
#     jieba.add_word(word)

# 简易停用词集合（JD高频无意义词汇）
STOP_WORDS = {"的", "和", "与", "及", "掌握", "熟悉", "了解", "精通", "能够", "负责", "相关", "等", "具有"}

def _tokens(value: str) -> Set[str]:
    """
    jieba分词版本，中英文混合JD专用，替代原生bigram方案
    :param value: 原始文本
    :return: 分词集合（小写、去重、过滤停用词）
    """
    # 统一小写处理英文
    lower_text = value.lower()

    # 1. 提取英文/数字技术术语（保留原有正则逻辑，保证专有名词完整）
    english_words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#.]{1,}", lower_text)

    # 2. jieba精确模式分词中文
    raw_cut = jieba.lcut(lower_text)
    chinese_tokens = []
    for word in raw_cut:
        # 只保留2字及以上中文，过滤单字、停用词
        if len(word) >= 2 and word not in STOP_WORDS and re.fullmatch(r"[\u4e00-\u9fff]+", word):
            chinese_tokens.append(word)

    # 合并英文术语 + 中文分词，转集合去重
    all_tokens = english_words + chinese_tokens
    return set(all_tokens)

class EvidenceStore:
    """储存和检索岗位描述证据的类，支持去重和检索。"""

    def __init__(
        self, 
        records: Iterable[JobRecord] = (),
        docs: Optional[List[Document]] = None,
        use_reranker: bool = False
    ):
        self.retriever = HybridRetriever(docs=docs, use_reranker=use_reranker)
        for record in records:
            self.add(record)

    def add(self, record: JobRecord):
        self.retriever.add_documents([record.to_document()])

    def retrieve(self, query: str, k: int = 12) -> list[JobRecord]:
        relevant_docs = self.retriever.search(query, k=k)
        return [JobRecord.from_document(doc.metadata, doc.page_content) for doc in relevant_docs]

    def reduplication_retrieve(self, query: str, k: int = 12) -> list[JobRecord]:
        query_tokens = _tokens(query)
        if not query_tokens:
            return []
        ranked: list[tuple[float, JobRecord]] = []
        docs = self.retriever.get_all_documents()
        for doc in docs:
            title_tokens = _tokens(doc.metadata.get("title", ""))
            text_tokens = _tokens(doc.page_content)
            title_overlap = len(query_tokens & title_tokens)
            text_overlap = len(query_tokens & text_tokens)
            if not text_overlap:
                continue
            score = 2.0 * title_overlap + text_overlap / math.sqrt(max(len(text_tokens), 1))
            # Newer JDs receive a small tie-breaker, never enough to hide relevance.
            score += 0.02 * int(record.year) if record.year.isdigit() else 0.0
            ranked.append((score, record))
        return [record for _, record in sorted(ranked, key=lambda item: item[0], reverse=True)[:k]]

    def supports_skill(self, role: str, skill: str, k: int = 12) -> SkillEvidence:
        patterns = SKILL_PATTERNS.get(skill, (skill,))
        candidates = self.reduplication_retrieve(f"{ROLE_QUERY_ALIASES.get(role, role)} {skill}", k=k)
        matched = [record for record in candidates if any(pattern.lower() in record.text.lower() for pattern in patterns)]
        providers = {record.provider for record in matched if record.provider}
        source_types = {record.source_type for record in matched if record.source_type}
        snippets = [_skill_snippet(record.description, patterns) for record in matched[:3]]
        count = len(matched)
        # Evidence quantity, source-type diversity and cross-company consistency
        # are all visible in the score; copied JDs were removed during ingestion.
        confidence = min(0.45, 0.15 * count) + min(0.20, 0.10 * len(providers)) + min(0.15, 0.15 * len(source_types))
        companies = {record.company for record in matched if record.company}
        confidence += min(0.20, 0.05 * len(companies))
        confidence = round(min(confidence, 1.0), 2)
        status = "已验证" if count >= 2 and confidence >= 0.5 else "待审核"
        return SkillEvidence(
            skill=skill,
            evidence_ids=[record.evidence_id for record in matched],
            evidence_count=count,
            provider_count=len(providers),
            source_type_count=len(source_types),
            confidence=confidence,
            status=status,
            snippets=snippets,
        )

    def to_jsonl(self, path: str | Path) -> None:
        output = Path(path)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", encoding="utf-8") as handle:
            for record in self.records:
                handle.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")

    @classmethod
    def from_jsonl(cls, path: str | Path) -> "EvidenceStore":
        with Path(path).open("r", encoding="utf-8") as handle:
            records = (JobRecord(**{key: value for key, value in json.loads(line).items() if key != "text"}) for line in handle if line.strip())
            return cls(records)

class JobDefinitionGenerator:
    """Generate structured role definitions and validate every skill against RAG evidence."""

    def __init__(self, store: EvidenceStore):
        self.store = store

    def generate(self, role: str) -> JobDefinition:
        required, bonus = ROLE_SKILLS.get(role, ((), ()))
        if not required:
            discovered = self._discover_skills(role)
            required, bonus = tuple(discovered[:4]), tuple(discovered[4:10])
        required_evidence = [self.store.supports_skill(role, skill) for skill in required]
        bonus_evidence = [self.store.supports_skill(role, skill) for skill in bonus]
        role_docs = self.store.reduplication_retrieve(ROLE_QUERY_ALIASES.get(role, role), k=8)
        evidence_ids = [record.evidence_id for record in role_docs]
        scenarios = self._scenarios(role_docs)
        responsibilities = [
            {"text": "参与需求分析、方案设计与功能交付，并沉淀可维护的技术文档。", "evidence_ids": evidence_ids[:3]},
            {"text": "围绕业务场景完成模型/检索能力集成、测试与持续优化。", "evidence_ids": evidence_ids[:3]},
            {"text": "与产品和工程团队协作，保障系统稳定性、质量与可观测性。", "evidence_ids": evidence_ids[:3]},
        ]
        all_skills = required_evidence + bonus_evidence
        return JobDefinition(
            role_name=role,
            core_responsibilities=responsibilities,
            required_skills=required_evidence,
            bonus_skills=bonus_evidence,
            typical_scenarios=scenarios,
            evidence_summary={
                "retrieved_jd_count": len(role_docs),
                "total_evidence_count": len(self.store.records),
                "verified_skill_count": sum(item.status == "已验证" for item in all_skills),
                "pending_review_skill_count": sum(item.status == "待审核" for item in all_skills),
                "evidence_ids": evidence_ids,
            },
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    def _discover_skills(self, role: str) -> list[str]:
        counts: Counter[str] = Counter()
        for record in self.store.retrieve(ROLE_QUERY_ALIASES.get(role, role), k=60):
            for skill, patterns in SKILL_PATTERNS.items():
                if any(pattern.lower() in record.text.lower() for pattern in patterns):
                    counts[skill] += 1
        return [skill for skill, _ in counts.most_common()]

    @staticmethod
    def _scenarios(records: Sequence[JobRecord]) -> list[dict[str, Any]]:
        keywords = ("智能客服", "金融", "电商", "企业服务", "知识库", "代码", "数据")
        scenarios: list[dict[str, Any]] = []
        corpus = " ".join(record.text for record in records)
        ids = [record.evidence_id for record in records[:3]]
        for keyword in keywords:
            if keyword in corpus:
                scenarios.append({"name": keyword + "相关业务场景", "evidence_ids": ids})
        return scenarios[:3] or [{"name": "企业智能化应用场景（待补充更多行业证据）", "evidence_ids": ids}]

    @staticmethod
    def validate_external_skills(role: str, skills: Sequence[str], store: EvidenceStore) -> list[SkillEvidence]:
        """Validate LLM/user-proposed skills before accepting them into a graph."""
        return [store.supports_skill(role, _clean(skill)) for skill in skills if _clean(skill)]


class LLMJobDefinitionGenerator(JobDefinitionGenerator):
    """Optional LLM wording layer; skills are still admitted only after validation."""

    SYSTEM_PROMPT = """你是岗位能力图谱助手。只能使用给定JD证据，不得补充常识或虚构技能。
请仅返回JSON对象：{"role_name": str, "core_responsibilities": [str],
"required_skills": [str], "bonus_skills": [str], "typical_scenarios": [str]}。
若证据不足，宁可返回空列表。"""

    def build_prompt(self, role: str) -> str:
        records = self.store.retrieve(ROLE_QUERY_ALIASES.get(role, role), k=8)
        evidence = [
            {
                "evidence_id": record.evidence_id,
                "title": record.title,
                "description": record.description[:1200],
                "source": {"file": record.source_file, "row": record.source_row, "provider": record.provider},
            }
            for record in records
        ]
        return f"目标岗位：{role}\n可用JD证据（JSON）：\n{json.dumps(evidence, ensure_ascii=False)}"

    def generate_with_llm(self, role: str, llm_client: Any) -> JobDefinition:
        """Ask the supplied client for wording, then bind/validate all proposed skills.

        A malformed response intentionally falls back to the deterministic result,
        so an unavailable model cannot interrupt evidence-library construction.
        """
        try:
            from langchain_core.messages import HumanMessage, SystemMessage

            raw = llm_client.generate_response(
                [SystemMessage(content=self.SYSTEM_PROMPT), HumanMessage(content=self.build_prompt(role))]
            )
            payload = _extract_json_object(raw)
        except Exception:
            return self.generate(role)
        if not isinstance(payload, dict):
            return self.generate(role)

        fallback = self.generate(role)
        required = self.validate_external_skills(role, _string_list(payload.get("required_skills")), self.store)
        bonus = self.validate_external_skills(role, _string_list(payload.get("bonus_skills")), self.store)
        # An LLM is not allowed to silently erase the evidence-backed baseline.
        if not required:
            required = fallback.required_skills
        if not bonus:
            bonus = fallback.bonus_skills
        evidence_ids = fallback.evidence_summary["evidence_ids"]
        responsibilities = [
            {"text": text, "evidence_ids": evidence_ids[:3]}
            for text in _string_list(payload.get("core_responsibilities"))[:5]
        ] or fallback.core_responsibilities
        scenarios = [
            {"name": text, "evidence_ids": evidence_ids[:3]}
            for text in _string_list(payload.get("typical_scenarios"))[:3]
        ] or fallback.typical_scenarios
        definition = JobDefinition(
            role_name=_clean(payload.get("role_name")) or role,
            core_responsibilities=responsibilities,
            required_skills=required,
            bonus_skills=bonus,
            typical_scenarios=scenarios,
            evidence_summary=fallback.evidence_summary,
            generated_at=datetime.now(timezone.utc).isoformat(),
            generation_mode="llm_evidence_validated",
        )
        definition.evidence_summary["llm_proposed_skill_count"] = len(_string_list(payload.get("required_skills"))) + len(_string_list(payload.get("bonus_skills")))
        return definition


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_clean(item.get("name", "")) if isinstance(item, dict) else _clean(item) for item in value if _clean(item.get("name", "") if isinstance(item, dict) else item)]


def _extract_json_object(value: Any) -> dict[str, Any] | None:
    text = str(value).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        loaded = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return loaded if isinstance(loaded, dict) else None


def build_evidence_store_from_csv(
    paths: Sequence[str | Path], *, max_rows: int | None = 5000, years: Iterable[str] | None = None
) -> EvidenceStore:
    loader = CSVJobLoader()
    return EvidenceStore(loader.iter_records(paths, max_rows=max_rows, years=set(years) if years else None))


def export_definition(definition: JobDefinition, json_path: str | Path, csv_path: str | Path | None = None) -> None:
    json_output = Path(json_path)
    json_output.parent.mkdir(parents=True, exist_ok=True)
    json_output.write_text(json.dumps(definition.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    if csv_path is None:
        return
    csv_output = Path(csv_path)
    csv_output.parent.mkdir(parents=True, exist_ok=True)
    with csv_output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["role_name", "skill", "category", "status", "confidence", "evidence_count", "evidence_ids", "snippets"])
        writer.writeheader()
        for category, skills in (("必备技能", definition.required_skills), ("加分技能", definition.bonus_skills)):
            for item in skills:
                writer.writerow({
                    "role_name": definition.role_name,
                    "skill": item.skill,
                    "category": category,
                    "status": item.status,
                    "confidence": item.confidence,
                    "evidence_count": item.evidence_count,
                    "evidence_ids": ";".join(item.evidence_ids),
                    "snippets": " | ".join(item.snippets),
                })

# ✅ 快速测试
if __name__ == "__main__":
    async def main():
        # 简单测试数据
        test_docs = [
            "人工智能（AI）是模拟人类智能的技术。",
            "RAG 技术通过检索外部知识来增强 LLM 的能力。",
            "Python 是数据科学中最受欢迎的编程语言。"
        ]
        
        # 初始化系统
        rag = RAGPipeline(model_name="Qwen/Qwen1.5-7B-Chat") # 假设使用 7B 模型测试qwen3-8b
        rag.add_documents(test_docs)
        
        # 提问
        answer = await rag.answer("什么是 RAG 技术？", stream=True)
        print(f"最终回答: {answer}")

    asyncio.run(main())
