import asyncio
import os
from data_loader import DataLoader
from csv_loader import CSVJobLoader
from rag_pipeline import RAGPipeline

csv_folder_path = r"D:/资料/挑战杯/岗位数据/"

async def main():
    # 1. 初始化数据加载器和 RAG 系统
    document_loader = CSVJobLoader()
    rag = RAGPipeline(model_name="Qwen/Qwen3-14B", use_reranker=True)  #Qwen/Qwen3-14B

    print(f"🚀 正在从 {csv_folder_path} 加载CSV文件...")
    loaded_documents = document_loader.load_csv_folder(folder_path=csv_folder_path, max_rows=10, years={"2023", "2024" , "2025" , "2026"})
    
    # 2. 将加载的文档添加到 RAG 的向量检索器中
    print(f"📦 已加载 {len(loaded_documents)} 个文档，正在添加到向量检索器...")
    rag.retriever.vector_retriever.add_documents(loaded_documents)
    synchronized_documents = rag.retriever.vector_retriever.get_all_documents()

    # 3. 同步更新 BM25 检索器的文档和索引
    print(f"🔄 正在同步更新 BM25 检索器，当前总文档数: {len(synchronized_documents)}...")
    rag.retriever.bm25_retriever.all_documents = synchronized_documents
    rag.retriever.bm25_retriever._build_retriever()

if __name__ == "__main__":
    # 确保输出目录存在
    if not os.path.exists(r".\data"):
        os.makedirs(r".\data")
        
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("🛑 用户中断，程序已停止。")
    except Exception as e:
        print(f"❌ 发生错误: {e}")
