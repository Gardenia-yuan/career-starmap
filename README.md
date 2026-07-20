# 人岗匹配：岗位定义 RAG 与证据增强

本仓库在通用混合检索 baseline 的基础上，新增了可直接用于挑战杯交付的岗位定义与能力项证据链模块。它面向大型招聘 CSV 流式建库，默认可离线运行，不会把模型生成内容当作事实写入图谱。

## 本次新增交付

- `loader/csv_loader.py`：流式读取招聘 CSV、去除复制 JD、建立候选证据集。
- `rag/evidence_store.py`：JD 检索、规则词表聚合及验证智能体结果落库。
- `rag/definition_generator.py`：离线/双智能体岗位定义生成与职责、场景验证。
- `rag/skill_extraction.py`、`rag/io.py`：离线技能抽取和 CSV/JSON/CSV 交付处理；`rag/rag_pipeline.py` 保留兼容导出接口。
- 岗位定义 JSON：岗位名称、职责、必备技能、加分技能、典型场景及证据汇总。
- 技能证据 CSV：技能、证据片段、证据数量、来源多样性、可信度和审核状态。
- 幻觉防控：无证据或证据不足的技能一律标为 `待审核`，不能以“已验证”进入图谱。

## 一次运行示例

使用 `uv`，以 2026 年 JD 抽样检索长岗位描述，并生成岗位定义和技能证据表：

```powershell
uv run python -m rag.run_rag `
  --input "D:\资料\挑战杯\岗位数据\人工智能招聘大数据2026.csv" `
  --requirement "构建企业知识库与智能问答系统，要求具备检索增强、向量库和大模型应用工程经验" `
  --role-name "企业知识库智能应用工程师" `
  --max-rows 5000 `
  --output data\job_definition.json `
  --skills-csv data\skill_evidence.csv
```

输出目录包括：

- `data/job_definition.json`：岗位定义，包含职责、必备技能、加分技能与证据汇总。
- `data/skill_evidence.csv`：能力项证据表，可直接导入图谱或供人工审核。

为取得更稳定的统计结果，正式跑数时可提高 `--max-rows`，仍会流式处理，不会全量载入数 GB 的原始 CSV。

若 `.env` 中已经配置模型服务，可在上述命令末尾添加 `--use-llm`。此时系统会启用双智能体流程：抽取智能体提出技能候选，验证智能体在同一批 JD 中逐项裁定。两者均不触发新的检索；技能验证模型异常或返回无效结构时，会仅对抽取到的候选技能回退至规则词表验证。

## 幻觉防控与可信度

流程为“检索 JD → 技能/职责/场景抽取 → 证据绑定 → 可信度计算 → 审核状态”。同一描述的复制 JD 在入库时按规范化描述去重，避免虚高；可信度由饱和证据强度、平台/公司多样性、来源类型和跨公司表述一致性共同计算。只有至少两条、来自至少两家公司的 JD 且可信度不低于 `0.65` 才标记为 `已验证`，其他技能均为 `待审核`。

当前岗位定义主流程位于 `rag/rag_pipeline.py`。对于用户输入的长岗位描述，先调用一次 `EvidenceStore.retrieve(description)`，再调用 `JobDefinitionGenerator.generate_from_records(description, records)`；后者只扫描这批 `records` 的 JD 文本，识别技能、提取证据片段并计算可信度，不会用岗位名/技能到全库再次检索或重排。

技能抽取采用“受控词表归一化 + 中文精确分词/英文边界匹配 + 要求段动态技术词”三层策略，且按 JD 标题和描述缓存，避免同一证据在多轮生成中重复扫描。离线模式会直接抽取 JD 原句作为职责和场景；若没有明确原句则返回空列表，不再输出硬编码的通用职责。

启用 `--use-llm` 后，[generator/llm_client.py](generator/llm_client.py) 中的两个角色按顺序协作：

- `JobDefinitionAgent`：只从固定 JD 证据集提出岗位名称、技能、职责和场景候选，并附上引用。
- `SkillVerifierAgent`：只审查候选技能，输出 `supported / unsupported / insufficient`、语义置信度、理由、可用 JD 引用及与 ID 一一对应的 `evidence_snippets`；不得新增技能。
- `ClaimVerifierAgent`：独立审查职责和场景候选，同样输出可定位的 `evidence_snippets`。若该智能体不可调用，系统复用 `LLMClient.encode_text` 的嵌入服务回退验证：每条 JD 按 400 token 窗口、64 token 重叠切分，所有窗口独立编码；候选职责/场景向量与窗口逐一计算余弦相似度，并取每条 JD 的最大值作为该 JD 的匹配分。

LLM 路径完全不调用 `_extract_skills_cached` 或 `build_skill_evidence`。验证通过需要验证智能体判为 `supported`、至少两条来自两家公司的引用，并满足综合置信度阈值；其他候选保留为 `待审核`。职责/场景优先由 `ClaimVerifierAgent` 审查，模型不可用时才走滑窗向量回退；两种路径均不再次检索，也不会被规则模板替换。

可用 `rag/run_rag.py` 直接运行该流程：

```powershell
uv run python -m rag.run_rag `
  --input "D:\资料\挑战杯\岗位数据\人工智能招聘大数据2026.csv" `
  --requirement "构建企业知识库与智能问答系统，要求具备检索增强、向量库和大模型应用工程经验" `
  --role-name "企业知识库智能应用工程师" `
  --max-rows 5000
```

新增逻辑的离线单元测试：

```powershell
uv run python -m unittest tests.test_rag_pipeline -v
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
