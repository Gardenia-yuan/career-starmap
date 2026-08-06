## Phase 2 完成总结 — 简历解析服务

### 已完成工作

#### 1. 配置管理修复 (`app/config.py`)

- **问题**：`config.py` 中缺少 `mineru_api_key`、`mineru_base_url`、`resume_upload_dir` 三个配置项，导致 `settings` 引用时抛出 `AttributeError`
- **修复**：在 `Settings` 类中添加了三个字段，并更新了默认值和默认路径
- **状态**：✅ 完成

#### 2. MinerU 云端 API 客户端 (`app/services/mineru_client.py`)

- 实现完整的 PDF → Markdown 云端转换管线：上传 → 解析 → 轮询 → 提取
- API 工作流：`POST /file/upload` → `POST /pdf/parse` → `GET /pdf/result`
- 支持上下文管理器 (`with`)，自动清理会话
- 当 `MINERU_API_KEY` 未配置时，`parser.py` 中的入口函数自动跳过 MinerU，无报错
- **状态**：✅ 完成

#### 3. 简历解析服务 (`app/services/parser.py`)

**解析管线**：
1. **格式转换**（三选一）：
   - 首选 MinerU 云端 API（更精准，支持复杂版面、表格、图片）
   - 自动回退 markitdown 本地库（无 API Key 时静默使用）
2. **LLM 结构化抽取**：使用 `BaseAgent` + `resume_parse` 提示词模板，从 Markdown 文本中提取结构化 JSON
3. **日期恢复**：从原始 Markdown 中提取包含月份的日期范围，回填到 LLM 提取的结果中
4. **Schema 校验**：通过 `ResumeData.model_validate()` 进行 Pydantic 校验

**正则修复**：
- `_MD_DATE_RE` 原正则仅匹配 en-dash (`\u2013`) 和 em-dash (`\u2014`) 作为范围分隔符，不支持常规连字符 `-`
- 修复：将字符集从 `[\u2013\u2014]` 扩展为 `[\u2013\u2014-]`，同时支持三种连字符
- 测试数据（`test_multiple_ranges`、`test_restore_year_only`）使用常规连字符，修复后全部通过
- **状态**：✅ 完成

#### 4. FastAPI 路由 (`app/routers/resume.py`)

- `POST /api/v1/resume/parse` 端点，接收 PDF/DOCX 简历上传
- 返回结构化 `ResumeData`（技能列表、工作经验、教育背景、项目经历等）
- 文件类型校验（仅允许 `.pdf`、`.docx`、`.doc`）
- 支持文件暂存到 `data/resume_uploads/`
- **状态**：✅ 完成

#### 5. BaseAgent 适配 LangChain v1 (`app/agents/base_agent.py`)

- **问题**：langchain v1（1.3.14）API 发生重大变更：
  - `create_react_agent` → `create_agent`
  - 输入格式从 `{"input": ...}` → `{"messages": [{"role": "user", "content": ...}]}`
  - 输出格式从 `{"output": "..."}` → `AgentState.messages[-1].content`
  - `ChatPromptTemplate` + `MessagesPlaceholder` → 直接 system_prompt 参数
- **修复**：完全重写 `BaseAgent`，使用新的 `create_agent` API 和新消息格式
- **`utils.py` 兼容**：`extract_text_from_response()` 已支持新 `AgentState` 格式（含 `messages` 键处理），无需改动
- **状态**：✅ 完成

#### 6. 单元测试完善 (`tests/test_resume_parser.py`)

- **日期抽取测试**（4 个，全部通过）：
  - `test_full_month_range`：完整日期范围
  - `test_present`：包含 "Present" 关键字
  - `test_no_dates`：无日期
  - `test_multiple_ranges`：多行多个日期范围 ✅ **原失败，正则修复后通过**
- **日期恢复测试**（4 个，全部通过）：
  - `test_restore_year_only`：仅年份 → 恢复为含月份 ✅ **原失败，正则修复后通过**
  - `test_already_has_months`：已有月份 → 不变
  - `test_no_markdown_dates`：无原始日期 → 不变
  - `test_empty_parsed`：空解析结果 → 不变
- **模型验证测试**（3 个，全部通过）：
  - `test_minimal_valid`、`test_empty_defaults`、`test_full_construction`
- **MinerU 客户端测试**（2 个，全部通过）：
  - `test_upload_mocked`：模拟上传
  - `test_no_api_key_skip`：无 API Key 静默跳过
- **LLM 集成测试**（3 个，标记为 `integration`，需 API Key 时执行）
- **状态**：✅ 完成（13/13 单元测试通过）

### MinerU 替换 markitdown 说明

**选择**：采用 MinerU 云端 API（https://mineru.net）作为主要 PDF 解析方案，markitdown 作为本地回退

**理由**：
- MinerU 对复杂版面（表格、多栏、图片等）解析精度显著优于 markitdown
- 云端调用，无需本地 GPU/模型部署
- 支持 PDF 和 Word 格式

**配置方式**：
- 在 `.env` 中添加 `MINERU_API_KEY` 和 `MINERU_BASE_URL`
- 未配置时自动跳过 MinerU，静默使用 markitdown 回退

### 遇到的问题与解决

| 问题 | 原因 | 解决 |
|------|------|------|
| `config.py` 缺少 MinerU 配置字段 | 先前实现的遗漏 | 添加 `mineru_api_key`、`mineru_base_url`、`resume_upload_dir` |
| `create_react_agent` 导入失败 | LangChain v1 API 变更 | 重写 `BaseAgent`，使用 `create_agent` 新 API |
| `__init__.py` 编码错误 | PowerShell 转义导致文件内容损坏 | 用 `Add File` 格式重新写入 |
| 日期范围正则不匹配常规连字符 | 正则仅匹配 en-dash，测试使用了常规 `-` | 在字符集中添加 `-` → `[\u2013\u2014-]` |
| PowerShell `&` 命令分隔符不支持 | PowerShell `&&` 和 `&` 均非有效分隔符 | 改用 `;` 或独立命令 |
| 路径名包含 `-` 被解析为参数 | 路径 `PJF-Baseline` 中的 `-` 被 PowerShell 当作参数前缀 | 使用 `-LiteralPath` 或完整引号包裹路径 |
| MinerU 云端 API 连接超时 | 测试环境无 API Key | 自动跳过 MinerU，无报错，回退 markitdown |
| `uv pip install` 首次超时 | 网络延迟 | 超时后安装实际成功，pytest 可用 |

### 耗时较长的指令记录

| 指令 | 耗时 | 说明 |
|------|------|------|
| `uv pip install pytest pytest-asyncio -q` | ~12s | 首次安装 pytest 及其依赖 |
| `pytest tests/test_resume_parser.py -v -m "not integration"` | ~7s | 完整单元测试运行（含导入时间） |
| `BaseAgent + LLMFactory import test` | ~6-9s | LangChain 首次加载模型库（缓存后更快） |

### Phase 2 项目文件结构（新增/修改）

```
PJF_Baseline/
├── app/
│   ├── config.py                    # [修改] 新增 MinerU + resume_upload 配置
│   ├── agents/
│   │   ├── base_agent.py            # [重写] 适配 LangChain v1 create_agent API
│   │   └── utils.py                 # [重写] 支持新 AgentState 格式
│   ├── services/
│   │   ├── mineru_client.py         # [新增] MinerU 云端 API 客户端
│   │   └── parser.py                # [新增] 简历解析服务（MinerU→markitdown→LLM→日期恢复）
│   └── routers/
│       ├── __init__.py              # [重写] 修复编码
│       └── resume.py                # [新增] 简历上传/解析 API
├── tests/
│   ├── conftest.py                  # [新增] 5 份测试简历 fixture
│   └── test_resume_parser.py        # [新增] 13 个单元测试 + 3 个集成测试
└── data/
    └── test_resumes/                # [新增] 5 份模拟简历 Markdown 文件
        ├── ai_engineer.md
        ├── data_scientist.md
        ├── full_stack.md
        ├── backend_engineer.md
        ├── nlp_engineer.md
        └── README.md
```

### 下一阶段 (Phase 3 — 岗位匹配)

Phase 2 完成后，下一阶段是岗位匹配服务，需要实现：

1. `app/services/ats_scorer.py` — ATS 三指标评分（关键词匹配 + 技能覆盖度 + 结构完整性）
2. `app/services/matcher.py` — 三段式匹配（HybridRetriever 粗召回 → LLM 精排 → ATS 评分 → 加权融合）
3. `app/routers/match.py` — 岗位匹配 API
4. 前端匹配页面 — Streamlit 前端展示
5. 100+ JD 匹配准确率验证

### MinerU v4 修正记录（2026-07-31）

早期 MinerU 客户端假设存在本地文件上传、解析和结果查询三个端点。根据 mineru_api.md，实际 API 为异步 URL 任务流程：

1. POST /api/v4/extract/task，以 JSON 中的 url 和 model_version 创建任务。
2. GET /api/v4/extract/task/{task_id} 查询 state。
3. 任务 done 后下载 full_zip_url，读取 ZIP 内的 full.md。

app/services/mineru_client.py 已按此流程重写，并修复了初始化时缺少 os 导入的问题。新增的模拟任务创建、轮询和 ZIP Markdown 下载测试已通过。

配置兼容性：MINERU_BASE_URL 可填写主机地址、API 根地址或完整的 /api/v4/extract/task 地址。已用当前环境验证密钥已读取，完整任务地址最终解析为 https://mineru.net/api/v4/extract/task。

注意：MinerU v4 只接受公网可访问的 HTTP(S) 文件 URL。当前前端上传文件位于本地临时目录，不能直接被 MinerU 云端访问，因此 parser.py 会安全回退到 markitdown。若要让用户上传实际走 MinerU，需要先接入对象存储、公开文件服务或签名 URL 服务，再调用 MinerUClient.extract_url()。

本轮测试：

| 命令 | 结果 | 耗时 |
| --- | --- | ---: |
| pytest tests/test_resume_parser.py -q -m "not integration" | 14 passed，3 个 LLM 集成测试跳过 | 3.60s |

本轮未调用真实 MinerU 云端，避免提交外部解析任务和消耗额度；给定 API Key 的实际连通性应在提供一个可公开访问的测试文件 URL 后验证。

### MinerU 本地签名上传修正（2026-07-31）

更新后的 mineru_api.md 提供了可直接上传本地文件的新接口，本节覆盖此前的 v4 URL 任务说明。

实际流程：

1. POST /api/v1/agent/parse/file，提交文件名、语言、表格、OCR、公式和可选页码范围。
2. 服务返回 task_id 和 OSS 签名 file_url。
3. 客户端 PUT 本地文件字节到 file_url。
4. 客户端轮询 GET /api/v1/agent/parse/{task_id}。
5. state 为 done 后下载 markdown_url。

此接口按提供文档不要求 API Key。MinerUClient 已实现 submit_file、get_task、wait_for_task 和 extract；parser.py 也移除了“没有 API Key 就跳过”的旧条件。当前旧 v4 配置地址会自动映射到新的 v1 agent 上传端点：

~~~text
https://mineru.net/api/v1/agent/parse/file
~~~

本地文件上传、轮询、Markdown 下载、失败回退测试全部使用模拟 HTTP 验证，结果为 15 passed。未提交真实云端任务，因此没有消耗外部服务额度。
