from FlagEmbedding import FlagReranker
from langchain_core.documents import Document


class Reranker:
    def __init__(self):
        # 初始化 BGE-Reranker 模型
        self.reranker = FlagReranker(r"E:\code\models\bge-reranker-large", use_fp16=True)
    def rerank(self, query, documents, k=5) -> list:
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

    def rerank_with_scores(self, query, documents, k=5) -> list[tuple[Document, float]]:
        # 将查询和文档对组合成输入
        query_pairs = [(query, document.page_content) for document in documents]
        
        # 使用 BGE-Reranker 计算相关性分数
        relevance_scores = self.reranker.compute_score(query_pairs)

        # 根据相关性分数对文档进行排序
        ranked_pairs = sorted(
            zip(documents, relevance_scores), key=lambda item: item[1], reverse=True
        )
        ranked_documents_with_scores = []
        for document, score in ranked_pairs:
            ranked_documents_with_scores.append((document, score))
        return ranked_documents_with_scores[:k]
