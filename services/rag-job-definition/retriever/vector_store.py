from typing import List, Optional
from langchain_openai import OpenAIEmbeddings
import os
os.environ["ANONYMIZED_TELEMETRY"] = "False" 
from langchain_chroma import Chroma
from langchain_core.documents import Document
import json
from dotenv import load_dotenv, find_dotenv
load_dotenv(find_dotenv())

class ChromaRetriever:
    """
    ChromaRetriever 是对 langchain_chroma.Chroma 的封装，提供了以下功能：
    - 初始化向量数据库连接
    - 添加文档到向量数据库（支持去重）
    - 检索相关文档
    """

    def __init__(
        self,
        documents: Optional[List[Document]] = None,
        persist_directory: str = "./data/chroma_db",
        collection_name: str = "text_memory",
        model_name: str = "BAAI/bge-m3", 
        api_base: Optional[str] = None,
        api_key: Optional[str] = None,
    ):
        self.persist_directory = persist_directory
        self.collection_name = collection_name

        resolved_base = api_base or os.getenv("EMBEDDING_API_BASE") or os.getenv("OPENAI_API_BASE")
        resolved_key = api_key or os.getenv("EMBEDDING_API_KEY") or os.getenv("OPENAI_API_KEY")
        if not resolved_base or not resolved_key:
            raise RuntimeError(
                "向量检索需要显式设置 EMBEDDING_API_BASE 和 EMBEDDING_API_KEY；"
                "离线流程请注入本地 retriever"
            )

        embeddings_client = OpenAIEmbeddings(
            model=model_name,
            openai_api_base=resolved_base,
            openai_api_key=resolved_key,
            chunk_size=50, # 限制并发，防止 429
            check_embedding_ctx_length=False 
        )

        # 初始化 Chroma 向量数据库
        # 这里只建立连接，不会覆盖已有数据
        self.embedding = embeddings_client
        self.vectorstore = Chroma(
            persist_directory=self.persist_directory,
            embedding_function=self.embedding,
            collection_name=self.collection_name
        )

        # 如果初始化时提供了文档，则添加到向量数据库
        if documents:
            self.add_documents(documents)
            
        # 打印当前向量数据库的文档数量

    def get_relevant_documents(self, query: str, k: int = 3):
        return self.vectorstore.similarity_search_with_score(query, k=k)

    def add_documents(self, documents: List[Document]):
        """
        向向量数据库中添加文档，支持去重。
        """
        if not documents:
            return

        # 1. 获取当前向量数据库中已存在的文档 ID
        stored_data = self.vectorstore.get()
        existing_ids = set(stored_data['ids'])

        pending_documents = []
        pending_ids = []

        # 2. 检查每个文档的 ID 是否已存在，若不存在则加入待写入列表
        for document in documents:
            # 优先使用 metadata 中的 chunk_id 作为唯一标识，如果没有则使用 document.id
            chunk_id = document.metadata.get("chunk_id") or document.id
            
            if not chunk_id:
                print(f"⚠️ 警告：文档缺少唯一标识 (chunk_id)，将跳过该文档: {document.page_content[:30]}...")
                continue
            
            # 如果该 chunk_id 已存在，则跳过
            if chunk_id in existing_ids:
                continue
                
            pending_documents.append(document)
            pending_ids.append(chunk_id)

        # 3. 将待写入的文档添加到向量数据库
        if pending_documents:
            print(f"📥 正在写入 {len(pending_documents)} 个新文档到向量数据库...")
            #  关键：必须显式传递 ids
            self.vectorstore.add_documents(pending_documents, ids=pending_ids)
        else:
            print("ℹ️ 没有新文档需要写入向量数据库。")

    def get_all_documents(self) -> List[Document]:
        stored_data = self.vectorstore.get()
        contents = stored_data.get('documents', [])
        metadatas = stored_data.get('metadatas', [])
        
        document_objects = []
        for index, content in enumerate(contents):
            metadata = metadatas[index] if metadatas and index < len(metadatas) and metadatas[index] else {}
            document_objects.append(Document(page_content=content, metadata=metadata))
            
        return document_objects

    def search(self, query: str, k: Optional[int] = None) -> List[Document]:
        result_count = k if k else 3
        return [document for document, _ in self.get_relevant_documents(query, k=result_count)]
    
    def clear(self):
        self.vectorstore.delete_collection()
        # 重新初始化向量数据库连接
        self.vectorstore = Chroma(
            persist_directory=self.persist_directory,
            embedding_function=self.embedding,
            collection_name=self.collection_name
        )
