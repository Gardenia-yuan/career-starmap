import os
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langchain_core.documents import Document


class Reranker:
    def __init__(
        self,
        model_name_or_path: str | None = None,
        *,
        use_fp16: bool | None = None,
    ) -> None:
        from FlagEmbedding import FlagReranker

        model = model_name_or_path or os.getenv("BGE_RERANKER_MODEL", "").strip()
        if not model:
            raise RuntimeError("启用重排时必须设置 BGE_RERANKER_MODEL 或显式传入模型路径")
        if use_fp16 is None:
            use_fp16 = os.getenv("BGE_RERANKER_USE_FP16", "false").lower() == "true"
        self.reranker = FlagReranker(model, use_fp16=use_fp16)

    def rerank(
        self,
        query: str,
        documents: Sequence["Document"],
        k: int = 5,
    ) -> list["Document"]:
        # 将查询和文档对组合成输入
        query_pairs = [(query, document.page_content) for document in documents]

        # 使用 BGE-Reranker 计算相关性分数
        relevance_scores = self.reranker.compute_score(query_pairs)

        # 根据相关性分数对文档进行排序
        ranked_pairs = sorted(
            zip(documents, relevance_scores), key=lambda item: item[1], reverse=True
        )
        ranked_documents = []
        for document, _ in ranked_pairs:
            ranked_documents.append(document)
        return ranked_documents[:k]
