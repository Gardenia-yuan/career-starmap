import json
from pathlib import Path
import json
from typing import Sequence, Iterable, Iterator, Any, List
from langchain_core.documents import Document
import csv
import hashlib
import sys
import re
import os
root = Path(__file__).parent.parent
if str(root) not in sys.path:
    sys.path.insert(0, str(root))

from rag.models import JobRecord

def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()

class CSVJobLoader:
    """Stream the supplied recruitment CSVs without loading them into memory."""

    FIELD_ALIASES = {
        "title": ("招聘岗位", "岗位名称", "职位名称"),
        "description": ("职位描述", "岗位描述", "职位详情"),
        "company": ("企业名称", "公司名称"),
        "city": ("工作城市", "城市"),
        "published_at": ("招聘发布日期", "发布日期"),
        "year": ("招聘发布年份", "年份"),
        "provider": ("来源", "数据来源"),
    }

    @classmethod
    def _value(cls, row: dict[str, str], key: str) -> str:
        return next((_clean(row.get(name)) for name in cls.FIELD_ALIASES[key] if _clean(row.get(name))), "")

    def iter_records(
        self,
        paths: Sequence[str | Path],
        *,
        max_rows: int | None = None,
        years: set[str] | None = None,
    ) -> Iterator[JobRecord]:
        emitted = 0
        for path_value in paths:
            path = Path(path_value)
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                for row_number, row in enumerate(reader, start=2):
                    title = self._value(row, "title")
                    description = self._value(row, "description")
                    year = self._value(row, "year")
                    if not title or not description or (years and year not in years):
                        continue
                    digest = hashlib.sha256(
                        f"{path.name}|{row_number}|{title}|{description[:128]}".encode("utf-8")
                    ).hexdigest()[:16]
                    yield JobRecord(
                        evidence_id=f"jd_{digest}",
                        title=title,
                        description=description,
                        company=self._value(row, "company"),
                        city=self._value(row, "city"),
                        published_at=self._value(row, "published_at"),
                        year=year,
                        provider=self._value(row, "provider"),
                        source_file=str(path),
                        source_row=row_number,
                    )
                    emitted += 1
                    if max_rows is not None and emitted >= max_rows:
                        return
    
    def load_csv(self, file_path: str, max_rows: int | None = None, years: Iterable[str] | None = None) -> List[Document]:
        """
        加载招聘JD CSV文件，每行JD转为一条Document，对齐load_markdown接口风格
        :param file_path: CSV文件路径
        :param max_rows: 最大读取行数限制
        :param years: 年份过滤集合，仅保留指定年份数据
        :return: 文档列表 List[Document]
        """
        # 文件存在性校验（对标load_markdown）
        if not os.path.exists(file_path):
            print(f"❌ 错误: 文件 {file_path} 不存在")
            return []

        filename = os.path.basename(file_path)
        loaded_documents = []
        try:
            # 复用已封装的iter_records流式读取
            record_iter = self.iter_records(
                paths=[file_path],
                max_rows=max_rows,
                years=years
            )

            for record in record_iter:
                # 元数据存入完整JD信息，用于向量库过滤检索
                metadata = {
                    "chunk_id": record.evidence_id,
                    "filename": filename,
                    "source": record.source_file,
                    "source_row": record.source_row,
                    "title": record.title,
                    "company": record.company,
                    "city": record.city,
                    "year": record.year,
                    "provider": record.provider,
                    "source_type": record.source_type
                }
                # page_content为岗位标题+描述文本，用于Embedding
                doc = Document(
                    page_content=record.text,
                    metadata=metadata
                )
                loaded_documents.append(doc)

            print(f"✅ 已处理 CSV: {file_path}, 生成 {len(loaded_documents)} 个 chunks。")
            return loaded_documents

        except Exception as e:
            print(f"❌ 处理 CSV 出错: {e}")
            return []

    def load_csv_folder(self, folder_path: str, max_rows: int | None = None, years: Iterable[str] | None = None) -> List[Document]:
        """
        批量加载指定文件夹下的所有CSV招聘JD文件
        :param folder_path: CSV文件夹路径
        :param max_rows: 最大读取行数限制
        :param years: 年份过滤集合，仅保留指定年份数据
        :return: 文档列表 List[Document]
        """
        if not os.path.isdir(folder_path):
            print(f"❌ 错误: 文件夹 {folder_path} 不存在或不是目录")
            return []

        all_documents = []
        for entry in os.scandir(folder_path):
            if entry.is_file() and entry.name.lower().endswith(".csv"):
                docs = self.load_csv(entry.path, max_rows=max_rows, years=years)
                all_documents.extend(docs)

        print(f"✅ 已处理文件夹 {folder_path}, 总共生成 {len(all_documents)} 个 chunks。")
        return all_documents

    def process_csv_to_jsonl(
        self,
        csv_src: str | Path,
        file_path: str | Path,
        max_rows: int | None = None,
        years: Iterable[str] | None = None,
    ) -> None:
        """
        读取CSV JD文件，解析为JobRecord，逐行导出为JSONL文件（一行一条JSON）
        :param csv_src: 原始CSV数据源文件路径
        :param file_path: 输出JSONL文件保存路径
        :param max_rows: 限制读取最大行数，None读取全部
        :param years: 年份过滤集合，仅保留指定年份JD
        """
        # 输出路径处理，自动创建父目录
        out_path = Path(file_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # 流式读取、逐行写入，不一次性加载所有数据到内存
        with out_path.open("w", encoding="utf-8") as f:
            for record in self.iter_records(paths=[csv_src], max_rows=max_rows, years=years):
                # 转字典并序列化为单行json，不缩进
                record_dict = record.to_dict()
                line_json = json.dumps(record_dict, ensure_ascii=False)
                f.write(line_json + "\n")

    
if __name__ == "__main__":
    # 测试示例
    loader = CSVJobLoader()
    loader.process_csv_to_jsonl(
        csv_src="D:/资料/挑战杯/岗位数据/人工智能招聘大数据2026.csv",
        file_path="data/jobs.jsonl",
        max_rows=10,
        years={"2023", "2024" , "2025" , "2026"}
    )
    loader.load_csv(
        file_path="D:/资料/挑战杯/岗位数据/人工智能招聘大数据2026.csv",
        max_rows=10,
        years={"2023", "2024" , "2025" , "2026"}
    )