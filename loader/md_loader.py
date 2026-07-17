import os
import json
import hashlib
from typing import List, Optional, Dict
from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter

class DataLoader:
    """
    DataLoader 用于加载和处理 Markdown 文件以及 md_process.py 生成的 JSON 文件。
    """

    def __init__(self, headers_to_split_on: Optional[List[tuple]] = None):
        # 初始化 MarkdownHeaderTextSplitter，默认按一级和二级标题切分
        self.headers_to_split_on = headers_to_split_on or [
            ("#", "Header 1"),
            ("##", "Header 2"),
        ]
        self.markdown_splitter = MarkdownHeaderTextSplitter(
            headers_to_split_on=self.headers_to_split_on, 
            strip_headers=False  # 保留标题在切分后的文本中
        )

    def _generate_chunk_id(self, source_path: str, index: int) -> str:
        """
        生成唯一的 chunk_id，格式为 pol_{文件夹哈希}_{index:04d}
        """
        normalized_path = source_path.replace("\\", "/").strip()
        # 使用文件夹名称生成哈希，确保不同文件夹下的同名文件不会冲突
        path_parts = normalized_path.split("/")
        directory_label = path_parts[-2] if len(path_parts) > 1 else path_parts[-1]
        directory_hash = hashlib.md5(directory_label.encode("utf-8")).hexdigest()[:12]
        return f"pol_{directory_hash}_{index:04d}"

    def load_markdown(self, file_path: str) -> List[Document]:
        """
        加载 Markdown 文件并按标题切分为多个 Document。
        每个 Document 的 metadata 中包含 chunk_id、filename、source 等信息。
        """
        if not os.path.exists(file_path):
            print(f"⚠️ 警告：文件不存在，无法加载 Markdown: {file_path}")
            return []

        filename = os.path.basename(file_path)
        try:
            with open(file_path, 'r', encoding='utf-8') as source_file:
                markdown_content = source_file.read()
            
            markdown_sections = self.markdown_splitter.split_text(markdown_content)
            
            loaded_documents = []
            for section_index, section in enumerate(markdown_sections):
                chunk_id = self._generate_chunk_id(file_path, section_index)
                
                # 为每个切分后的 section 创建 Document，并附加 metadata
                metadata = {
                    "chunk_id": chunk_id,
                    "filename": filename,
                    "source": file_path,
                    **section.metadata
                }
                
                loaded_documents.append(Document(page_content=section.page_content, metadata=metadata))
            
            print(f"✅ 已从 Markdown 加载 {len(loaded_documents)} 条文档: {file_path}")
            return loaded_documents
        except Exception as e:
            print(f"❌ 加载 Markdown 失败: {e}")
            return []

    def load_json(self, file_path: str) -> List[Document]:
        """
        加载 JSON 文件，假设 JSON 文件是 md_process.py 输出的格式。
        """
        loaded_documents = []
        try:
            with open(file_path, 'r', encoding='utf-8') as source_file:
                data = json.load(source_file)
                # 确保 data 是一个列表，每个元素是一个字典，包含 content 和 metadata
                if isinstance(data, list):
                    for record in data:
                        content = record.get("content", "")
                        metadata = record.get("metadata", {})
                        # 如果 metadata 中没有 chunk_id，则生成一个基于文件名和索引的唯一标识
                        if "id" in record and "chunk_id" not in metadata:
                            metadata["chunk_id"] = record["id"]
                        
                        loaded_documents.append(Document(page_content=content, metadata=metadata))
            print(f"✅ 已从 JSON 加载 {len(loaded_documents)} 条文档: {file_path}")
        except Exception as e:
            print(f"❌ 加载 JSON 失败: {e}")
        return loaded_documents

    def load_json_folder(self, folder_path: str) -> List[Document]:
        """
        加载指定文件夹下的所有 JSON 文件，并返回所有加载的 Document。
        """
        collected_documents = []

        # 遍历文件夹中的所有文件
        for filename in os.listdir(folder_path):
            # 只处理以 .json 结尾的文件
            if filename.endswith(".json"):
                file_path = os.path.join(folder_path, filename)
                
                # 加载当前 JSON 文件
                current_documents = self.load_json(file_path)
                
                # 将当前文件加载的文档添加到总集合中
                collected_documents.extend(current_documents)

        print(f"📦 已从文件夹 {folder_path} 加载总计 {len(collected_documents)} 条文档。")
        return collected_documents

    def load_jsonl(self, file_path: str, content_key: str = "text") -> List[Document]:
        """
        加载 JSONL 文件，假设 JSONL 文件是 md_process.py 输出的格式。
        content_key 参数指定每条 JSON 对象中用于提取文本内容的键。
        """
        loaded_documents = []
        try:
            with open(file_path, 'r', encoding='utf-8') as source_file:
                for line_index, line in enumerate(source_file):
                    data = json.loads(line)
                    content = data.get(content_key, "")
                    if content:
                        metadata = data.get("metadata", data)
                        if "chunk_id" not in metadata:
                            metadata["chunk_id"] = f"line_{line_index}"
                        loaded_documents.append(Document(page_content=content, metadata=metadata))
            print(f"✅ 已从 JSONL 加载 {len(loaded_documents)} 条文档: {file_path}")
        except Exception as e:
            print(f"❌ 加载 JSONL 失败: {e}")
        return loaded_documents

    def process_directory(self, dir_path: str) -> List[Document]:
        """
        处理指定目录下的所有 Markdown 文件。
        """
        accumulated_documents = []
        if not os.path.exists(dir_path):
            return []
        
        for root_path, _, filenames in os.walk(dir_path):
            for filename in filenames:
                if filename.endswith(".md"):
                    markdown_path = os.path.join(root_path, filename)
                    accumulated_documents.extend(self.load_markdown(markdown_path))
        return accumulated_documents
