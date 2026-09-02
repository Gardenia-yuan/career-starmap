"""Load sampled recruitment JSONL records into LangChain Documents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from langchain_core.documents import Document

from rag.models import JobRecord


class SampleJSONLLoader:
    """Convert ``top207岗位抽样记录.jsonl`` records to RAG-compatible Documents."""

    FIELD_ALIASES = {
        "title": ("招聘岗位", "岗位名称", "职位名称"),
        "description": ("职位描述", "岗位描述", "职位详情"),
        "company": ("企业名称", "公司名称"),
        "city": ("工作城市", "城市"),
        "published_at": ("招聘发布日期", "发布日期"),
        "year": ("招聘发布年份", "年份"),
        "provider": ("来源", "数据来源"),
        "min_salary": ("最低月薪",),
        "max_salary": ("最高月薪",),
        "education_requirement": ("学历要求",),
        "experience_requirement": ("要求经验",),
    }

    @staticmethod
    def _clean(value: Any) -> str:
        return str(value or "").strip()

    @classmethod
    def _value(cls, row: dict[str, Any], key: str) -> str:
        for name in cls.FIELD_ALIASES[key]:
            value = cls._clean(row.get(name))
            if value:
                return value
        return ""

    def iter_documents(self, path: str | Path) -> Iterator[Document]:
        input_path = Path(path)
        if not input_path.is_file():
            raise FileNotFoundError(f"JSONL 文件不存在：{input_path}")

        seen_ids: set[str] = set()
        with input_path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    sample = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"第 {line_number} 行不是合法 JSON：{exc}") from exc
                if not isinstance(sample, dict):
                    raise ValueError(f"第 {line_number} 行 JSON 顶层必须是对象")

                sample_id = self._clean(sample.get("sample_id"))
                if not sample_id:
                    raise ValueError(f"第 {line_number} 行缺少 sample_id")
                if sample_id in seen_ids:
                    raise ValueError(f"第 {line_number} 行 sample_id 重复：{sample_id}")
                seen_ids.add(sample_id)

                raw_record = sample.get("record")
                if not isinstance(raw_record, dict):
                    raise ValueError(f"第 {line_number} 行缺少 record 对象：{sample_id}")
                title = self._value(raw_record, "title")
                description = self._value(raw_record, "description")
                if not title or not description:
                    raise ValueError(
                        f"第 {line_number} 行缺少招聘岗位或职位描述：{sample_id}"
                    )

                source_file = self._clean(sample.get("source_file"))
                source_row = sample.get("source_row_number", 0)
                try:
                    source_row = int(source_row)
                except (TypeError, ValueError):
                    source_row = 0
                record = JobRecord(
                    evidence_id=sample_id,
                    title=title,
                    description=description,
                    company=self._value(raw_record, "company"),
                    city=self._value(raw_record, "city"),
                    published_at=self._value(raw_record, "published_at"),
                    year=self._value(raw_record, "year"),
                    provider=self._value(raw_record, "provider"),
                    source_file=source_file,
                    source_row=source_row,
                    source_type="JD_SAMPLE",
                    min_salary=self._value(raw_record, "min_salary"),
                    max_salary=self._value(raw_record, "max_salary"),
                    education_requirement=self._value(raw_record, "education_requirement"),
                    experience_requirement=self._value(raw_record, "experience_requirement"),
                )
                metadata = record.to_document_metadata()
                metadata.update(
                    {
                        "sample_id": sample_id,
                        "position_rank": int(sample.get("position_rank", 0) or 0),
                        "canonical_position": self._clean(
                            sample.get("canonical_position")
                        ),
                        "source_line": int(sample.get("source_line_number", 0) or 0),
                        "global_record_number": int(
                            sample.get("global_record_number", 0) or 0
                        ),
                    }
                )
                yield Document(page_content=record.text, metadata=metadata)

    def load_jsonl(self, file_path: str | Path, max_rows: int | None = None) -> list[Document]:
        documents: list[Document] = []
        for document in self.iter_documents(file_path):
            documents.append(document)
            if max_rows is not None and len(documents) >= max_rows:
                break
        print(f"已处理 JSONL：{file_path}，生成 {len(documents)} 个 Documents。")
        return documents
