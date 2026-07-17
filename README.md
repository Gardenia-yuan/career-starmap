# 人岗匹配：岗位定义 RAG 与证据增强

本仓库在通用混合检索 baseline 的基础上，新增了可直接用于挑战杯交付的岗位定义与能力项证据链模块。它面向大型招聘 CSV 流式建库，默认可离线运行，不会把模型生成内容当作事实写入图谱。

## 本次新增交付

- `job_rag/cli.py`：流式读取招聘 CSV、去除复制 JD、建立 JSONL 证据库。
- `job_rag/pipeline.py`：基于检索证据生成 `AI Agent工程师`、`RAG工程师` 等岗位定义；技能逐项绑定证据 ID、来源文件和行号。
- 岗位定义 JSON：岗位名称、职责、必备技能、加分技能、典型场景及证据汇总。
- 技能证据 CSV：技能、证据片段、证据数量、来源多样性、可信度和审核状态。
- 幻觉防控：无证据或证据不足的技能一律标为 `待审核`，不能以“已验证”进入图谱。

## 一次运行示例

使用 `uv`，以 2025–2026 年的 JD 抽样建立可演示的证据库，并生成两个重点岗位的交付物：

```powershell
uv run python -m job_rag.cli run `
  --input "D:\资料\挑战杯\岗位数据\人工智能招聘大数据2025.csv" "D:\资料\挑战杯\岗位数据\人工智能招聘大数据2026.csv" `
  --years 2025,2026 `
  --max-rows 5000 `
  --output-dir data\job_rag_output
```

输出目录包括：

- `rag_evidence_library.jsonl`：RAG 证据库。每条记录保留 `source_file`、`source_row`、平台、公司与发布日期。
- `AI_Agent工程师_definition.json`、`RAG工程师_definition.json`：岗位定义。
- `*_skill_evidence.csv`：能力项证据表，可直接导入图谱或供人工审核。

为取得更稳定的统计结果，正式跑数时可提高 `--max-rows`，仍会流式处理，不会全量载入数 GB 的原始 CSV。

若 `.env` 中已经配置模型服务，可在上述命令末尾添加 `--use-llm`。此时模型只负责把已检索的 JD 整理成职责、技能和场景 JSON；其输出技能会再次逐条检索校验，解析失败、无证据或证据不足时自动降级为离线结果/`待审核`，不会直接写入能力图谱。

## 幻觉防控与可信度

流程为“检索 JD → 技能匹配 → 证据绑定 → 可信度计算 → 审核状态”。同一描述的复制 JD 在入库时按规范化描述去重，避免虚高；可信度由独立 JD 数、公司/来源多样性和来源类型共同计算。至少两条独立证据且分数达到阈值才标记为 `已验证`，其他技能均为 `待审核`。这使模型后续仅负责组织表述，不能绕过证据校验。

新增逻辑的离线单元测试：

```powershell
uv run python -m unittest tests/test_job_rag.py -v
```

---

# 原通用 RAG Baseline

本手册旨在指导参赛同学从零搭建一个基于 **粗排（向量+BM25）+ 精排（Reranker）** 架构的 RAG（检索增强生成）问答系统。 

---

## 1. 环境配置与准备

### 1.1 基础环境
确保已安装 `Miniconda` 或 `Anaconda`，并配置好 Python 环境。建议使用 Python 3.10+。

### 1.2 API 配置
本项目使用 **硅基流动 (SiliconFlow)** 提供的 API 服务。在项目根目录创建 `.env` 文件并填入以下内容：

由于langchain的接口会自动在请求的时候添加url的后缀/chat/completions，所以不需要像一般的文档里写的一样url为：
https://api.siliconflow.cn/v1/chat/completions

```ini
# 硅基流动 API Key
OPENAI_API_KEY="your_api_key_here"
OPENAI_API_BASE="https://api.siliconflow.cn/v1/"

# (可选) 搜索引擎 API
TAVILY_API_KEY="your_tavily_key"
```

### 1.3 安装依赖
```bash
pip install langchain-openai langchain-chroma langchain-community jieba FlagEmbedding tenacity python-dotenv
```

---

测试接口:

```python
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage
from dotenv import load_dotenv, find_dotenv
# 加载环境变量
load_dotenv(find_dotenv())
# 配置 API 参数
model_name = "Qwen/Qwen3-14B"

# 初始化模型实例
llm = ChatOpenAI(
    model=model_name,
    temperature=0.7,
    max_tokens=8192
)

# 创建消息列表
messages = [
    HumanMessage(content="介绍一下你自己")
]

# 调用模型
response = llm.invoke(messages)

# 打印结果
print("生成的回复：")
print(response.content)
```

## 2. RAG 系统架构图

本 Baseline 采用了工业界标准的混合检索架构，确保在海量文档中也能精准定位信息：

```text
用户提问 (Query)
    │
    ├──────► [粗排 A] 向量检索 (ChromaDB + BGE-M3) ──┐
    │                                              ├─► [RRF 排名融合] ─► 候选文档 (Top 20)
    ├──────► [粗排 B] 关键词检索 (BM25 + Jieba) ────┘           │
    │                                                          │
    ▼                                                          ▼
[LLM 最终回答] ◄──── [Prompt 组装] ◄── [Top 5 文档] ◄── [精排 BGE Reranker]
```

---

## 3. 核心模块实现说明

### 3.1 数据加载与切分 (`data_loader.py`)
*   **Markdown 标题切分**：使用 `MarkdownHeaderTextSplitter` 识别文档层级。
*   **稳定 ID 生成**：基于文件名哈希生成 `chunk_id`，防止重复入库导致的数据污染。

### 3.2 混合检索系统 (`hybrid_retriever.py`)
*   **语义理解 (Vector)**：通过向量相似度捕捉意思相近但表达不同的内容。
*   **精确匹配 (BM25)**：通过词频统计捕捉特定的专有名词。
*   **RRF 算法**：将两者的排名进行融合，取长补短。

### 3.3 精排重排序 (`bge_reranker.py`)
*   使用本地加载的 `BGE-Reranker-Large` 模型对初步筛选出的文档进行打分，确保交给 LLM 的上下文是最相关的。

### 3.4 问答 Pipeline (`rag_pipeline.py`)
*   **Prompt 模板**：引导模型仅根据上下文回答，避免幻觉。

---

## 4. 快速运行指南

### 步骤 A：预处理数据
如果你有大量的 Markdown 文档，可以运行 `md_process.py` 进行预处理，生成 `processed_chunks.json`。

### 步骤 B：执行问答
创建或运行 `run_rag.py` 脚本

---

## 5. 常见问题 (FAQ)

1.  **为什么检索不到内容？**
    *   检查 `vector_retriever.py` 中的 `persist_directory` 路径是否正确。
    *   确认原始 Markdown 是否有正确的标题层级（# 和 ##）。
2.  **模型回答胡言乱语？**
    *   可能没有检索到问题相关问答，尝试提高检索精度
3.  **运行速度慢？**
    *   精排 Reranker 会占用一定 CPU/GPU。如果机器配置较低，可以在 `RAGPipeline` 初始化时设置 `use_reranker=False`。
