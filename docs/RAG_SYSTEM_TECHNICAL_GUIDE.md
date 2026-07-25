# 人岗匹配 RAG 系统技术使用指南

## 1. 系统定位

本模块把招聘数据中的职位描述（JD）转化为可追溯的岗位定义，供岗位能力图谱、简历匹配、前端展示和人工审核使用。它解决的不是通用问答，而是以下闭环：

```text
用户岗位需求
  -> 混合检索召回相关 JD
  -> 在固定 JD 集合中抽取岗位技能、职责和典型场景
  -> 逐项绑定证据、计算可信度并标记审核状态
  -> 输出岗位定义 JSON 与技能证据 CSV
```

核心约束是“先召回一次，再在召回结果内生成”。用户输入可以是简短岗位名，也可以是较长的岗位描述；后续技能、职责和场景处理均只使用这次召回得到的 `JobRecord`，不会再根据某个技能词或岗位名进行二次检索。

## 2. 代码结构与职责

| 模块 | 主要职责 | 对外应关注的接口 |
| --- | --- | --- |
| `loader/csv_loader.py` | 流式读取招聘 CSV，字段别名适配，生成可溯源 JD | `CSVJobLoader.iter_records()` |
| `rag/models.py` | 岗位、技能证据、岗位定义的数据模型 | `JobRecord`、`SkillEvidence`、`JobDefinition` |
| `retriever/hybrid_retriever.py` | 向量召回与 BM25 召回、RRF 融合、可选重排序 | `HybridRetriever.search()` |
| `rag/evidence_store.py` | 管理 JD 证据库，唯一召回入口，构造技能证据 | `EvidenceStore.retrieve()` |
| `rag/skill_extraction.py` | 离线受控词表技能抽取与片段校验 | `extract_skills()` |
| `rag/definition_generator.py` | 离线生成、LLM 生成、技能/职责/场景验证与回退 | `JobDefinitionGenerator`、`LLMJobDefinitionGenerator` |
| `rag/semantic_verifier.py` | 职责/场景验证智能体不可用时的滑窗向量回退 | `SlidingWindowSemanticVerifier` |
| `generator/llm_client.py` | 模型客户端及三个智能体提示词 | `LLMClient`、三个 Agent |
| `rag/io.py` | CSV 建库、JSON/CSV 导出、调用链日志 | `build_evidence_store_from_csv()`、`export_definition()` |
| `rag/rag_pipeline.py` | 兼容旧代码的门面接口 | `RAGPipeline` 及常用类导出 |

## 3. 数据模型与证据定位

### 3.1 `JobRecord`

每条招聘 JD 对应一个 `JobRecord`。其中 `evidence_id` 是整个系统的证据主键，`source_file` 和 `source_row` 用于定位原始 CSV。下游模块不应丢弃这些字段。

常用字段：

| 字段 | 含义 |
| --- | --- |
| `evidence_id` | JD 唯一证据 ID，例如 `jd_xxx` |
| `title` / `description` | 岗位标题与原始职位描述 |
| `company` / `provider` | 公司与招聘平台，用于多样性统计 |
| `city` / `year` / `published_at` | 筛选和展示辅助信息 |
| `source_file` / `source_row` | 原始招聘数据定位信息 |

### 3.2 `SkillEvidence`

每个技能在输出中都是独立的证据对象，包含：

- `skill`：规范化后的技能名称，或 LLM 提出的候选名称。
- `evidence_ids`、`snippets`：引用的 JD 与对应原文片段。
- `evidence_count`、`company_count`、`provider_count`、`source_type_count`：证据规模与来源多样性。
- `confidence`：0 到 1 的可信度。
- `status`：`已验证` 或 `待审核`。
- `verifier_verdict`、`verifier_reason`：LLM 验证模式下的独立裁定及理由。

### 3.3 `JobDefinition`

最终岗位定义包含 `role_name`、`required_skills`、`bonus_skills`、`core_responsibilities`、`typical_scenarios` 和 `evidence_summary`。职责、场景也保留 `evidence_ids`、`evidence_snippets`、`status`、`semantic_confidence` 与验证方法，前端可据此提供“查看证据”与“待人工审核”交互。

## 4. 检索与生成流程

### 4.1 招聘 CSV 建库

`CSVJobLoader.iter_records()` 按行读取 CSV，因此适合大文件。它支持以下常见字段名：岗位标题（`招聘岗位`、`岗位名称`、`职位名称`）、描述（`职位描述`、`岗位描述`、`职位详情`）以及公司、城市、发布日期、年份、来源等。

`EvidenceStore` 接收这些记录并同步写入混合检索器：

```text
Chroma 向量召回             ->
                               RRF 融合 -> 可选 BGE Reranker -> Top-K JD
BM25 + Jieba 关键词召回      ->
```

默认业务入口使用 `k=12`。CLI 为减少启动与推理成本，创建 `EvidenceStore` 时默认关闭重排序；其他调用方可根据设备能力设置 `use_reranker=True`。

## 5. 两条生成路径

### 5.1 离线路径

不传 `--use-llm` 时，系统从固定 JD 集合中执行受控词表抽取：

1. 基于 `rag/config.py` 的 `SKILL_PATTERNS` 匹配技能别名。
2. 中文技能按分词/文本匹配，英文和符号技能按词边界匹配，避免如 `git` 命中 `digit`。
3. 汇总每项技能的 JD 数、公司数、平台数、来源类型数和跨公司表述一致性。
4. 基于证据强度、公司多样性、来源类型多样性和一致性计算可信度。
5. 仅当证据数不少于 2、公司数不少于 2、可信度不低于 0.65 时标记为 `已验证`；其余均为 `待审核`。
6. 从原始 JD 句子中抽取职责和场景，不生成无来源的通用模板句。

离线模式不需要模型服务，适合批量基线、离线演示或模型服务不可用时使用。词表以外的技能是否被识别取决于当前抽取配置，新增领域技术词应维护 `SKILL_PATTERNS` 并补充测试。

### 5.2 LLM 多智能体路径

传 `--use-llm` 时，系统使用三个角色，所有角色都只能处理本次已召回的 JD：

| 角色 | 输入 | 输出与边界 |
| --- | --- | --- |
| `JobDefinitionAgent` | 用户需求 + JD 证据 | 提出岗位名、必备/加分技能、职责、场景候选及引用；不负责真伪裁定 |
| `SkillVerifierAgent` | 技能候选 + 同一批 JD | 逐项输出 `supported` / `unsupported` / `insufficient`、置信度、证据 ID、逐条证据片段和理由；不能新增技能 |
| `ClaimVerifierAgent` | 职责/场景候选 + 同一批 JD | 独立验证职责和场景，输出相同类型的证据与裁定；不能改写候选 |

技能在 LLM 验证模式下只有同时满足以下条件才为 `已验证`：验证结论为 `supported`、至少引用 2 条 JD、至少来自 2 家公司、综合可信度不低于 0.70，并且每个引用都有可在原 JD 中核验的证据片段。否则保留为 `待审核`，不会作为已确认图谱事实。

## 6. 失败回退与验证语义

系统的降级行为是设计的一部分，调用方应读取 `generation_mode`、`skill_verification_mode` 和各条目的 `verification_method`：

| 失败位置 | 回退结果 | 不会发生的行为 |
| --- | --- | --- |
| 岗位定义智能体不可用或返回非 JSON | 完整回退至离线 JD 规则抽取 | 不会中断，也不会把模型猜测写入结果 |
| 技能验证智能体不可用/返回无效结构 | 仅验证已提出的技能候选，回退至规则词表证据 | 不会把全部技能直接标为待审核，也不再检索 |
| 职责/场景验证智能体不可用/无效 | 回退至滑动窗口语义验证 | 不会回退为职责规则模板，也不再检索 |

职责/场景的向量回退使用 `LLMClient.encode_text()`。为满足嵌入模型 512 token 输入限制，单条 JD 会按约 400 token 窗口切分，窗口重叠 64 token；候选职责/场景向量与该 JD 的所有窗口分别计算余弦相似度，取最大值作为这条 JD 的匹配分。输出中的 `jd_match_scores`、`window_tokens` 和 `overlap_tokens` 可用于调试和展示。

“已验证”只表示满足当前自动证据规则，不等同于最终业务真值。图谱入库或对外发布前，仍应按 `status` 对 `待审核` 结果设置人工审核流程。

## 7. 环境准备

项目使用 `uv`，要求 Python `>=3.13`。在项目根目录执行：

```powershell
uv sync
```

LLM 模式需要根目录 `.env` 中配置模型服务。当前 `LLMClient` 读取：

```ini
MODELSCOPE_BASE_URL="https://<your-model-endpoint>/v1"
MODELSCOPE_API_KEY="<your-api-key>"
```

聊天模型默认是 `Qwen/Qwen3.5-27B`，嵌入模型为 `BAAI/bge-large-zh-v1.5`。不要把 API 密钥提交到仓库、日志或导出文件中。离线路径也会初始化检索器，首次运行可能需要下载或加载向量/重排序相关模型；资源受限时使用 CLI 默认的 `use_reranker=False`。

## 8. 命令行调用

`rag/run_rag.py` 中的 `main1()` 是可配置的 CLI，可以作为团队脚本入口。当前文件的 `__main__` 默认调用的是带硬编码路径的 `main2()` 本地演示函数，因此若需使用 CLI 参数，请将末尾调用切换为 `main1()`，或在自己的调用脚本中直接复用下方 Python API。

离线模式：

```powershell
uv run python -m rag.run_rag `
  --input "D:\资料\挑战杯\岗位数据\人工智能招聘大数据2026.csv" `
  --requirement "构建企业知识库与智能问答系统，要求具备检索增强、向量数据库和大模型应用工程经验" `
  --role-name "企业知识库智能应用工程师" `
  --max-rows 5000 `
  --years "2025,2026" `
  --output data\job_definition.json `
  --skills-csv data\skill_evidence.csv
```

启用智能体时，在命令末尾增加：

```powershell
  --use-llm
```

参数说明：

| 参数 | 说明 |
| --- | --- |
| `--input` | 一个或多个招聘 CSV 路径 |
| `--requirement` | 岗位名或长岗位需求描述 |
| `--role-name` | 人工指定的岗位名称；长描述建议填写 |
| `--max-rows` | 最多读取的 JD 数，默认 5000 |
| `--years` | 可选年份过滤，逗号分隔 |
| `--use-llm` | 启用岗位定义智能体和验证智能体 |
| `--output` | 岗位定义 JSON 输出路径 |
| `--skills-csv` | 技能证据 CSV 输出路径 |

注：实际运行时推荐使用智能体模式以达到更好效果。

## 9. Python 集成方式

### 9.1 从 CSV 到导出

```python
from rag.io import build_evidence_store_from_csv, export_definition
from rag.definition_generator import JobDefinitionGenerator, LLMJobDefinitionGenerator
from generator.llm_client import LLMClient

store = build_evidence_store_from_csv(
    [r"D:\资料\挑战杯\岗位数据\人工智能招聘大数据2026.csv"],
    max_rows=5000,
    years={"2025", "2026"},
    use_reranker=False,
)

requirement = "需要构建企业 RAG 知识库和智能问答系统，支持多路召回、重排序和服务部署。"

# 离线：definition = JobDefinitionGenerator(store).generate(requirement, role_name="RAG 工程师")
definition = LLMJobDefinitionGenerator(store).generate_with_llm(
    requirement,
    LLMClient(),
    role_name="RAG 工程师",
)

export_definition(definition, "data/job_definition.json", "data/skill_evidence.csv")
```

### 9.2 另一种调用方式

已有代码可继续使用 `RAGPipeline`：

```python
from loader.csv_loader import CSVJobLoader
from rag.rag_pipeline import RAGPipeline

documents = CSVJobLoader().load_csv(r"D:\资料\挑战杯\岗位数据\人工智能招聘大数据2026.csv",
        max_rows=5000,
        years={"2023", "2024", "2025", "2026"},
)
result = RAGPipeline(documents).generate_definition("请定义一个企业知识库 RAG 岗位")
```

该兼容接口默认走 LLM 生成，并返回字典；需要明确选择离线或 LLM、传入 `k`、控制重排序或获得模型对象时，优先使用 9.1 的显式接口。

### 9.3 过程性输出

`io.py`中的`write_chain_log`和`write_agent_log`函数可以保存系统运行时的过程性输出，方便观察其思考过程，如果不需要这些输出可以注释相关区域。

## 10. 输出与下游接入

### 10.1 JSON

`job_definition.json` 可供岗位详情页、能力图谱构建和匹配模块消费。建议下游至少保留：

```text
role_name
required_skills[] / bonus_skills[]
  - skill, confidence, status, evidence_ids, snippets
core_responsibilities[] / typical_scenarios[]
  - text 或 name, status, evidence_ids, evidence_snippets
evidence_summary
generation_mode
```

图谱模块可将 `status="已验证"` 的技能作为候选正式节点；`待审核` 技能可展示为候选节点或进入审核队列，不能与已确认技能混合统计。

### 10.2 CSV

`skill_evidence.csv` 以“每技能一行”导出，包含岗位名、技能分类、审核状态、可信度、证据数、公司/平台多样性、验证结论、理由、证据 ID 与片段。它适合人工审核、可视化看板和图谱批量导入。

### 10.3 推荐的数据关联方式

下游以 `evidence_id` 关联原始 JD，以规范化后的 `skill` 关联能力图谱节点。不要仅以展示文本或片段做主键；片段可能因模型摘要和模糊片段校验而与原文存在轻微标点、空白或表述差异。

## 11. 测试与常见问题

执行核心回归测试：

```powershell
uv run python -m unittest tests.test_rag_pipeline -v
```

测试覆盖一次检索约束、离线抽取、LLM 技能验证、规则词表回退、职责/场景滑窗向量回退、400/64 token 窗口配置、嵌入复用和证据片段模糊校验。

常见排查方向：

| 现象 | 排查方式 |
| --- | --- |
| 没有检索结果 | 检查 CSV 列名是否在 `FIELD_ALIASES` 中，确认年份筛选和 `max_rows`，检查输入文件编码为 UTF-8-SIG/UTF-8 |
| LLM 路径直接回退 | 检查 `.env` 的 `MODELSCOPE_BASE_URL`、`MODELSCOPE_API_KEY` 和模型服务连通性；检查日志中的 Agent 返回是否为 JSON |
| 已验证技能过少 | 这是跨 JD、跨公司与可信度阈值共同作用的正常结果；先检查召回结果是否覆盖多个公司，而不是直接降低阈值 |
| 职责/场景为待审核 | 检查验证智能体是否提供与 ID 对应的证据片段；若走滑窗回退，检查 `semantic_confidence` 和 `jd_match_scores` |
| 运行较慢或显存不足 | 先关闭重排序，降低 `max_rows` 做样本调试，再扩大数据规模 |

## 12. 团队协作约定

- 新增技能词时，同步维护 `rag/config.py`、至少一个测试案例和图谱节点映射。
- 修改可信度阈值、验证状态或证据字段时，同步通知图谱、前端和审核模块；这些属于跨模块数据契约。
- 不要在下游通过二次检索“补证据”，应记录为新的岗位定义生成任务，保证输出的证据范围一致。
- 模型调用链日志会写入 `rag/io.py` 中配置的本地 `data/output` 路径，仅用于调试和审计；正式部署应改为可配置的受控日志目录，并避免保留不必要的原始数据。
