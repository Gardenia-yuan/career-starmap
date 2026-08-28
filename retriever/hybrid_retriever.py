from typing import List, Dict, Optional, Sequence
from langchain_core.documents import Document
from .BM25_retriever import BM25RetrieverWrapper
from .vector_store import ChromaRetriever
from .bge_reranker import Reranker

class HybridRetriever:
    def __init__(self, docs=None, use_reranker: bool = True):
        # 1. 初始化向量检索器
        self.vector_retriever = ChromaRetriever(docs)
        
        # 2. 同步 BM25 检索器的文档和索引
        synchronized_documents = self.vector_retriever.get_all_documents()
        
        if not synchronized_documents and not docs:
            print("⚠️ 警告：初始化时未提供文档，BM25 检索器将为空。")
            synchronized_documents = []
        elif not synchronized_documents and docs:
            synchronized_documents = docs

        # 3. 初始化 BM25 检索器
        self.bm25_retriever = BM25RetrieverWrapper(synchronized_documents)
        
        # 4. 初始化 Reranker
        self.use_reranker = use_reranker
        if self.use_reranker:
            try:
                self.reranker = Reranker()
                print("✅ Reranker 初始化成功。")
            except Exception as e:
                print(f"❌ Reranker 初始化失败: {e}")
                self.use_reranker = False
        
        print(f"🔄 HybridRetriever 初始化完成，当前总文档数: {len(synchronized_documents)}")

    def add_documents(self, texts: Sequence[str | Document], metadatas: Optional[List[dict]] = None):
        """
        向检索器中添加新文档，并同步更新 BM25 检索器。
        """
        new_documents = []
        for index, text in enumerate(texts):
            if isinstance(text, Document):
                new_documents.append(text)
                continue
            metadata = metadatas[index] if metadatas else {"chunk_id": f"doc_{index}"}
            new_documents.append(Document(page_content=text, metadata=metadata))
            
        # 1. 将新文档添加到向量检索器
        self.vector_retriever.add_documents(new_documents)
        
        # 2. 同步更新 BM25 检索器的文档和索引
        synchronized_documents = self.vector_retriever.get_all_documents()
        self.bm25_retriever.all_documents = synchronized_documents
        self.bm25_retriever._build_retriever()
        
        print(f"📦 已添加 {len(new_documents)} 个新文档，当前总文档数: {len(synchronized_documents)}")

    def search_with_scores(
        self,
        query: str, 
        k: int = 5,
        candidate_k: int = 20,
        rrf_k: int = 60
    ) -> list[tuple[Document, float]]:
        """
        执行混合检索：
        """
        
        # 1. 获取候选文档
        k = max(1, k)
        candidate_k = max(k, candidate_k)
        vector_matches = self.vector_retriever.get_relevant_documents(query, k=candidate_k)
        vector_documents = [document for document, _ in vector_matches]
        lexical_documents = self.bm25_retriever.retrieve(query, k=candidate_k)

        # 2. 使用 RRF (Reciprocal Rank Fusion) 对候选文档进行融合
        rrf_scores: Dict[str, float] = {}
        documents_by_content: Dict[str, Document] = {}

        def accumulate_rrf(documents: List[Document]):
            for rank, document in enumerate(documents):
                content = document.page_content
                if content not in documents_by_content:
                    documents_by_content[content] = document
                    rrf_scores[content] = 0.0
                rrf_scores[content] += 1.0 / (rrf_k + rank + 1)

        accumulate_rrf(vector_documents)
        accumulate_rrf(lexical_documents)

        # 3. 根据 RRF 分数对文档进行排序
        ordered_contents = sorted(rrf_scores, key=lambda content: rrf_scores[content], reverse=True)
        
        rrf_results = []
        for content in ordered_contents[:candidate_k]:
            doc = documents_by_content[content]
            score = rrf_scores[content]
            rrf_results.append((doc, score))

        rrf_docs = [doc for doc, _ in rrf_results]

        # 4. 如果启用了 Reranker，则对 RRF 结果进行重新排序
        if self.use_reranker and rrf_docs:
            return self.reranker.rerank_with_scores(query, rrf_docs, k=k)
        
        return rrf_results[:k]

        def search(
            self,
            query: str,
            k: int = 5,
            candidate_k: int = 20,
            rrf_k: int = 60
        ) -> list[Document]:
            """
            执行混合检索并返回文档列表。
            """
            results_with_scores = self.search_with_scores(query, k=k, candidate_k=candidate_k, rrf_k=rrf_k)
            return [doc for doc, _ in results_with_scores]

