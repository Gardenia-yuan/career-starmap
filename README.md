# PJF Baseline

面向 XH-202621“多源异构数据驱动岗位和能力图谱构建”赛题的简历-岗位服务模块。当前已实现简历解析、岗位匹配、人岗差距分析和学习路径规划，并提供 FastAPI 接口与 Streamlit 操作界面。

本 README 仅描述仓库当前可运行的能力，不包含尚未实现的新一代信息技术岗位全景图谱构建与图谱可视化功能。

## 已实现功能

| 功能 | 说明 |
| --- | --- |
| 简历解析 | 接收 PDF、DOCX、DOC、Markdown，Markdown 直接读取，其他格式使用 MinerU 云解析并在失败时回退到 MarkItDown；再由 LLM 生成结构化 `ResumeData`。 |
| 岗位匹配 | 用 Chroma 向量检索、BM25 和 RRF 召回 JD；以紧凑的技能、技术栈和经历摘要作为简历检索文本；再结合 ATS 规则评分排序。 |
| 人岗差距分析 | 根据目标岗位检索 JD 证据，提取岗位技能要求，并比较简历中的当前技能等级，输出差距和总体匹配率。 |
| 学习路径规划 | 根据差距分析结果、JSON 证据目录和运行时技能嵌入向量展开前置技能、排序并绑定学习资源。 |
| Web 服务与前端 | FastAPI 提供 REST API、OpenAPI 文档；Streamlit 提供岗位匹配、差距分析和学习路径页面。 |

## 系统流程

```text
PDF / DOCX / DOC 简历
        |
        v
文档转 Markdown (MinerU -> MarkItDown)
        |
        v
LLM 结构化解析 -> ResumeData
        |
        +--> 岗位匹配
        |      紧凑简历查询 -> Chroma + BM25 + RRF -> ATS 评分 -> Top-K JD
        |
        +--> 人岗差距分析
        |      目标岗位 JD 证据 -> 技能要求 -> 简历技能差距
        |
        +--> 学习路径规划
               技能差距 + 前置依赖 + 学习资源 -> 分阶段学习路径
```

## 目录说明

```text
app/                    FastAPI、业务服务、Agent、Pydantic 模型
  routers/              简历、匹配、差距分析、学习路径 API
  services/             解析、ATS、匹配、差距分析、学习路径编排
  agents/               LLM Agent 与规则学习路径调度器
frontend/               Streamlit 前端
rag/                    JD 证据库、技能抽取与岗位定义生成
retriever/              Chroma、BM25、RRF 混合检索
loader/                 招聘 CSV 到 JobRecord 的加载器
data/                   Chroma 持久化索引、学习资源和技能依赖数据
tests/                  API、匹配、差距分析和学习路径测试
```

## 环境要求

- Python 3.13 或更高版本
- 可访问 OpenAI 兼容接口的模型服务，用于简历结构化解析和人岗差距分析
- 已准备的 JD 向量库 `data/chroma_db`
- 可选：MinerU API。未配置或调用失败时会自动回退到本地 MarkItDown 文档转换。

项目使用 `uv` 管理依赖：

```powershell
uv sync
```

在项目根目录配置 `.env`。不要把真实密钥提交到版本库：

```dotenv
OPENAI_API_KEY=<OpenAI-compatible API key>
OPENAI_BASE_URL=https://<provider>/v1/
CHAT_MODEL=<chat model name>
EMBEDDING_MODEL=BAAI/bge-m3

# 可选：用于更高质量的 PDF/Word 转 Markdown
MINERU_API_KEY=<MinerU API key>
MINERU_BASE_URL=https://mineru.net/api/v4/
```

`OPENAI_API_KEY` 同时供聊天模型和 Chroma 的嵌入客户端使用。模型服务需兼容 OpenAI API 格式并支持所配置的嵌入模型。

## 启动

先启动后端：

```powershell
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

再在另一个终端启动前端：

```powershell
uv run streamlit run frontend/main.py --server.address 127.0.0.1 --server.port 8501
```

启动后可访问：

| 地址 | 用途 |
| --- | --- |
| `http://127.0.0.1:8000/health` | 后端健康检查 |
| `http://127.0.0.1:8000/docs` | Swagger/OpenAPI 文档 |
| `http://127.0.0.1:8501` | Streamlit 前端 |

若已使用仓库中的虚拟环境，也可将上述 `uv run` 替换为 `\.venv\Scripts\python.exe -m` 对应模块命令。

## JD 索引准备

运行时的 `EvidenceStore` 从 `data/chroma_db` 打开已持久化的 Chroma 集合，并基于其中的文档在内存中构建 BM25 索引。后端启动不会自动读取 CSV 或重建向量库。

已有索引时可直接启动服务。导入新的招聘 CSV 时，可使用仓库提供的 RAG 命令示例：

```powershell
uv run python rag/run_rag.py `
  --input D:\path\to\jobs.csv `
  --requirement "后端开发工程师" `
  --role-name "后端开发工程师"
```

该命令会用 `CSVJobLoader` 将 CSV 中的每条有效 JD 写入 Chroma，并额外生成一份岗位定义和技能证据文件。CSV 至少应包含可映射到“岗位名称”和“职位描述”的列；支持的中文字段别名见 [`loader/csv_loader.py`](loader/csv_loader.py)。

## API

所有接口返回 JSON。上传接口只接受 `.pdf`、`.docx` 和 `.doc` 文件。

### 健康检查

```http
GET /health
```

```json
{
  "status": "ok",
  "version": "0.1.0"
}
```

### 解析简历

```http
POST /api/v1/resume/parse
Content-Type: multipart/form-data
```

表单字段：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `file` | 是 | PDF、DOCX 或 DOC 简历 |

示例：

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/resume/parse `
  -F "file=@D:\path\to\resume.pdf"
```

响应主体为 `ResumeData`，包含摘要、技术技能、工作经历、教育背景、项目和证书等结构化字段。

### 岗位匹配

```http
POST /api/v1/match/jobs
Content-Type: multipart/form-data
```

| 字段 | 必填 | 约束/说明 |
| --- | --- | --- |
| `file` | 是 | PDF、DOCX 或 DOC 简历 |
| `top_k` | 否 | 返回岗位数，1 到 20，默认 10 |
| `target_role` | 否 | 用户期望岗位，最多 120 字符 |

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/match/jobs `
  -F "file=@D:\path\to\resume.pdf" `
  -F "top_k=10" `
  -F "target_role=计算机视觉工程师"
```

返回 `MatchResponse`：

```json
{
  "resume": {"technical_skills": ["Python", "PyTorch"]},
  "total_jds_considered": 20,
  "matches": [
    {
      "evidence_id": "jd_xxx",
      "title": "算法工程师",
      "company": "示例公司",
      "city": "北京",
      "match_score": {
        "hybrid_score": 92.4,
        "llm_score": 76.0,
        "ats_score": 76.0,
        "overall": 82.9
      },
      "skill_overlap": ["Python"],
      "missing_skills": ["PyTorch"]
    }
  ]
}
```

岗位匹配的运行时默认关闭 LLM 精排，`llm_score` 会使用 ATS 分数降级，以避免模型服务不可用时中断匹配。`JobMatcher` 中保留了可选的 LLM 异步精排实现，供后续启用。

### 人岗差距分析

```http
POST /api/v1/analyze/gap
Content-Type: multipart/form-data
```

| 字段 | 必填 | 约束/说明 |
| --- | --- | --- |
| `file` | 是 | PDF、DOCX 或 DOC 简历 |
| `target_role` | 是 | 目标岗位名称，1 到 120 字符 |
| `target_job_description` | 否 | 用户提供的岗位描述，最多 16000 字符；提供后优先作为分析依据 |

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/analyze/gap `
  -F "file=@D:\path\to\resume.pdf" `
  -F "target_role=计算机视觉工程师"
```

当未提供 `target_job_description` 时，服务检索相关 JD 作为证据上下文；岗位名称会保留完整语义，并补充命中的技能词典别名。返回结果包含每项技能的岗位要求等级、当前等级、是否存在差距、判断依据、置信度和总体匹配率。

### 学习路径规划

```http
POST /api/v1/plan/learning-path
Content-Type: application/json
```

请求体是上一个“人岗差距分析”接口返回的完整 `GapAnalysisResponse`，不需要重复上传简历。

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/plan/learning-path `
  -H "Content-Type: application/json" `
  --data-binary "@gap_analysis.json"
```

响应包含：

- `gap_analysis`：原始差距分析结果；
- `learner_profile`：已有技能、缺失技能、待补前置技能等；
- `learning_path`：分阶段技能、阶段目标、预计时长和学习资源链接。

学习顺序由 `data/learn_path_analysis/skill_dependencies_evidence.json` 的依赖关系决定，资源来自 `data/learn_path_analysis/learning_resources_evidence.json`，技能特征来自 `skill_description_evidence.json`。

## Streamlit 使用方式

1. 在“岗位匹配”页上传简历，可选填写期望岗位，选择返回数量后执行匹配。结果会保留在当前浏览器会话中，切换导航后返回页面仍可查看和下载 JSON。
2. 在“人岗差距分析”页上传简历并填写目标岗位。可粘贴明确 JD 以替代检索到的岗位证据。
3. 切换到“学习路径”页，基于当前会话中的差距分析结果生成学习计划并查看资源链接。

### 导入已导出的 JSON

侧边栏的“启用 JSON 结果导入”默认关闭。打开后，在对应页面的导入面板选择之前下载的 JSON 文件并点击导入即可，导入结果会复用现有页面渲染，不会调用后端接口：

| 页面 | 支持的导出文件 | 写入的会话结果 |
| --- | --- | --- |
| 岗位匹配 | `job_match_results.json` | `match_result` |
| 人岗差距分析 | `skill_gap_analysis.json` | `gap_analysis_result` |
| 学习路径 | `learning_path.json` | `learning_path_result`，同时恢复差距分析上下文 |

关闭开关后不会显示导入控件，原有的简历上传、在线分析和结果缓存流程不受影响。导入 JSON 仅在当前 Streamlit 会话内生效，不会修改后端数据库或 Chroma 索引。

## 数据与运行边界

- `data/chroma_db` 是 JD 向量库的持久化位置；删除或移动它会导致无法召回既有 JD。
- BM25 索引由 Chroma 中的文档在启动时重建，服务启动时间与索引规模相关。
- `data/learn_path_analysis/skill_dependencies_evidence.json`、`learning_resources_evidence.json` 和 `skill_description_evidence.json` 是学习路径的证据数据源。
- SQLite 数据库会在启动时初始化，但当前 API 主要返回即时结果，不提供历史任务查询接口。
- 上传至 `/api/v1/resume/parse` 的文件会写入 `data/resume_uploads` 以便追溯；其余上传接口使用临时文件完成转换。

## 测试

```powershell
.venv\Scripts\python.exe -X utf8 -m pytest tests\test_jd_matcher.py tests\test_gap_analyzer.py tests\test_learning_planner.py tests\test_match_api.py tests\test_analysis_api.py tests\test_learning_api.py -q
```

建议在 Windows PowerShell 中保留 `-X utf8`，避免第三方库输出 emoji 时触发 GBK 控制台编码异常。

简历提取的无标注原文证据评测命令如下：

```powershell
.venv\Scripts\python.exe -X utf8 scripts\evaluate_resume_source_alignment.py `
  data\evaluation\resume_source_outputs.jsonl `
  --output output\resume_source_alignment_report.json
```

该评测使用 `ResumeData.raw_text` 做证据对齐，不依赖人工结构化答案；默认要求 100 份独立样本，完整指标和边界说明见 [`docs/简历提取原文证据评测实施记录.md`](docs/简历提取原文证据评测实施记录.md)。

## 主要依赖

- FastAPI、Uvicorn、Pydantic Settings
- Streamlit、HTTPX
- LangChain、OpenAI-compatible API、Chroma
- jieba、rank-bm25
- MinerU、MarkItDown
- SQLAlchemy、aiosqlite
