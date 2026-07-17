import os
import json
import hashlib
from langchain_text_splitters import MarkdownHeaderTextSplitter

def generate_chunk_id(source_path: str, index: int) -> str:
    """
    生成唯一的 chunk_id，格式为 pol_{文件夹哈希}_{index:04d}
    """
    normalized_path = source_path.replace("\\", "/").strip()
    parent_name = normalized_path.split("/")[-2]
    parent_hash = hashlib.md5(parent_name.encode("utf-8")).hexdigest()[:12]
    return f"pol_{parent_hash}_{index:04d}"

def process_markdown_to_json(input_md_path, output_json_path):
    """
    处理单个 Markdown 文件，将其按标题切分为多个部分，并将每个部分保存为 JSON 格式。
    """
    
    # 1. 检查文件是否存在
    if not os.path.exists(input_md_path):
        print(f"❌ 错误：文件不存在，无法处理: {input_md_path}")
        return

    # 获取文件名
    filename = input_md_path.replace("\\", "/").strip().split("/")[-2]

    # 2. 读取 Markdown 文件内容
    try:
        with open(input_md_path, 'r', encoding='utf-8') as source_file:
            markdown_text = source_file.read()
    except Exception as e:
        print(f"❌ 读取 Markdown 文件失败: {e}")
        return

    # 3. 配置分割器
    # 定义标题规则，指定哪些标题级别用于切分
    heading_rules = [
        ("#", "Header 1"),
        ("##", "Header 2"),
        # ("###", "Header 3"),
        # ("####", "Header 4"), 
    ]

    # 初始化 MarkdownHeaderTextSplitter
    markdown_splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=heading_rules, 
        strip_headers=False 
    )

    # 4. 执行分割
    markdown_sections = markdown_splitter.split_text(markdown_text)
    
    print(f"✅ 已将 Markdown 文件切分为 {len(markdown_sections)} 个部分。")

    # 5. 构建输出 JSON 结构
    serialized_records = []
    for section_index, section in enumerate(markdown_sections):
        
        # 提取内容和元数据
        content = section.page_content
        base_metadata = section.metadata

        # 生成唯一的 chunk_id
        chunk_id = generate_chunk_id(input_md_path, section_index)

        # 构建最终的 metadata，包含 chunk_id、文件名、切分索引、内容长度等信息
        final_metadata = {
            "chunk_id": chunk_id,           # 唯一标识
            "filename": filename,           # 文件名
            "chunk_index": section_index,   # 切分索引
            "length": len(content),         # 内容长度
            "source_path": input_md_path.replace("\\", "/"),  # 原始文件路径
            **base_metadata                 # 其他原始元数据
        }

        # 构建输出记录
        output_record = {
            "id": chunk_id,
            "metadata": final_metadata,
            "content": content
        }
        serialized_records.append(output_record)

    with open(output_json_path, 'w', encoding='utf-8') as output_file:
            json.dump(serialized_records, output_file, ensure_ascii=False, indent=2)

    print(f"✅ 已将切分后的内容保存为 JSON 文件: {output_json_path}，共 {len(serialized_records)} 条记录。")

# 主函数入口
if __name__ == "__main__":
    # 输入的 Markdown 文件路径
    input_file = "data/01_招生问答/full.md" 
    
    # 输出的 JSON 文件路径
    output_file = "data/01_招生问答/processed_chunks.json"
    

    # 调用处理函数
    process_markdown_to_json(input_file, output_file)
