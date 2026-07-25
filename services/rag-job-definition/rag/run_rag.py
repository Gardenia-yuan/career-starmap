"""从用户的长岗位描述生成可追溯岗位定义的命令行示例。"""

from __future__ import annotations

import argparse

import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent.parent))

from loader.csv_loader import CSVJobLoader
from rag.rag_pipeline import EvidenceStore, JobDefinitionGenerator, LLMJobDefinitionGenerator, export_definition, RAGPipeline

def main1() -> None:
    print("main1()")
    parser = argparse.ArgumentParser(description="基于一次 JD 检索生成岗位定义和技能证据表。")
    parser.add_argument("--input", nargs="+", required=True, help="招聘 CSV 路径")
    parser.add_argument("--requirement", required=True, help="用户输入的岗位名称或较长岗位描述")
    parser.add_argument("--role-name", help="人工确认的岗位名称；长描述场景建议提供")
    parser.add_argument("--output", default="data/job_definition.json")
    parser.add_argument("--skills-csv", default="data/skill_evidence.csv")
    parser.add_argument("--max-rows", type=int, default=5000)
    parser.add_argument("--years", help="逗号分隔的招聘发布年份，例如 2025,2026")
    parser.add_argument("--use-llm", action="store_true", help="启用带引用的岗位定义智能体（需配置 .env）")
    args = parser.parse_args()

    years = {item.strip() for item in args.years.split(",") if item.strip()} if args.years else None
    records = list(CSVJobLoader().iter_records(args.input, max_rows=args.max_rows, years=years))
    store = EvidenceStore(records, use_reranker=False)
    if args.use_llm:
        from generator.llm_client import LLMClient

        definition = LLMJobDefinitionGenerator(store).generate_with_llm(
            args.requirement, LLMClient(), role_name=args.role_name
        )
    else:
        definition = JobDefinitionGenerator(store).generate(args.requirement, role_name=args.role_name)
    export_definition(definition, args.output, args.skills_csv)
    print(f"已基于 {definition.evidence_summary['retrieved_jd_count']} 条检索 JD 生成：{args.output}")


def main2():
    loader = CSVJobLoader()
    documents = loader.load_csv(
        "D:/资料/挑战杯/岗位数据/人工智能招聘大数据2026.csv",
        max_rows=3000,
        years={"2023", "2024", "2025", "2026"},
    )
    rag = RAGPipeline(documents)
    definition = rag.generate_definition(
        requirement="我需要搭建一套企业级RAG（检索增强生成）系统，要求有知识库管理、多路召回、重排序和LLM生成能力。请帮我定义这个岗位。",
    )

    # 可选：导出生成的岗位定义和技能证据
    export_definition(definition, "data/job_definition.json", "data/skill_evidence.csv")


if __name__ == "__main__":
    main1()
