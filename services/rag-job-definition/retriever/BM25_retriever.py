from typing import List, Optional
from langchain_community.retrievers import BM25Retriever
from langchain_core.documents import Document
import jieba

def jieba_preprocess(text: str) -> List[str]:
    """使用 jieba 对中文文本进行分词"""
    tokens = jieba.cut(text)
    return list(tokens)

class BM25RetrieverWrapper:
    """
    BM25RetrieverWrapper 是对 langchain_community.retrievers.BM25Retriever 的封装， 
    以便在内存中维护一份完整的文档列表，并提供动态添加文档和检索功能。
    主要功能：
    - 动态添加文档
    - 执行 BM25 检索
    """

    def __init__(self, documents: List[Document], k: int = 5):
        """
        初始化 BM25RetrieverWrapper
        """
        self.k = k
        # 1. 初始化文档列表
        self.all_documents = documents if documents else list()
        
        # 2. 初始化 BM25 检索器
        if self.all_documents:
            self._build_retriever()
        else:
            self.retriever = None

    def _build_retriever(self):
        """
        根据当前文档列表重建 BM25 检索器
        """
        print(f"🔄 正在构建 BM25 检索器，当前文档数: {len(self.all_documents)}")
        # print(f"Building BM25 retriever; documents: {len(self.all_documents)}")
        self.retriever = BM25Retriever.from_documents(
            documents=self.all_documents,
            k=self.k,
            preprocess_func=jieba_preprocess
        )

    def add_documents(self, new_docs: List[Document]):
        """
        向 BM25 检索器中添加新文档，并重建检索器。
        """
        if not new_docs:
            return
        
        # 这里也可以加去重逻辑
        self.all_documents.extend(new_docs)
        self._build_retriever()

    def retrieve(self, query: str, k: Optional[int] = None) -> List[Document]:
        """
        根据查询执行 BM25 检索。
        """
        if not self.retriever:
            print("⚠️ 警告：BM25 检索器未初始化，无法执行检索。")
            # print("Warning: BM25 retriever is not initialized.")
            return []
        
        # 设置检索结果数量
        result_count = self.k if k is None else k
        self.retriever.k = result_count
        
        return self.retriever.invoke(query)
    
    def search(self, query: str, k: Optional[int] = None) -> List[Document]:
        """
        这是一个简化的接口，直接调用 retrieve 方法。
        """
        return self.retrieve(query, k)

# 测试用例
if __name__ == "__main__":
    docs = [
            # === 基本信息 ===
            Document(page_content="<face_0> 的名字是 小明"),
            Document(page_content="<face_0>星座是处女座"),
        ]

    # 1. 初始化
    bm25 = BM25RetrieverWrapper(docs, k=5)
    
    # 2. 检索测试
    results = bm25.retrieve("<face_0>的名字是什么", k=6)
    for r in results:
        print("-", r.page_content)
