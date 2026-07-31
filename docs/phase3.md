# Phase 3: 岗位匹配

更新时间：2026-07-30

## 完成范围

本阶段已完成实施方案中 Phase 3 的以下内容：

1. ATS 三指标加权。
2. 基于 JD 向量库的三段式匹配。
3. LLM 精排 Prompt 与异步批处理封装。
4. 岗位匹配 API。
5. 前端匹配页。
6. 自动化测试、真实库烟测与可复跑评测工具。

100+ JD 准确率目标需要人工标注的相关性评测集；当前仓库没有该数据，不能据此宣称达到 90%。已补充评测脚本，待标注集就绪后可直接执行。

## 实现结构

    ResumeData
        -> EvidenceStore.retrieve(query)
        -> Top 2K JD candidates
        -> LLM rerank_candidates() (batch=5, concurrency=3)
        -> ATS compute_ats_score()
        -> 0.40 * LLM + 0.35 * ATS + 0.25 * hybrid rank
        -> sorted Top K JDMatchResult

### ATS 三指标

[ats_scorer.py](../app/services/ats_scorer.py) 提供纯规则评分，无需 LLM：

| 指标 | 权重 | 口径 |
| --- | ---: | --- |
| keyword_match | 0.45 | JD 技能目录中已在简历出现的比例 |
| skills_coverage | 0.35 | 简历与 JD 规范化技能集合的 Jaccard 相似度 |
| structure_completeness | 0.20 | 摘要、经历、教育、技能四个简历模块是否存在 |

JD 与简历都复用 rag/config.py 的技能目录。SQL 与 MySQL 的别名采用具体技能优先规则，避免同一个 MySQL 技能同时按 SQL 与 MySQL 重复计入 Jaccard 集合。

### 三段式匹配

[matcher.py](../app/services/matcher.py) 的 JobMatcher：

- 阶段 1：将目标岗位偏好与简历全文组成查询，调用 EvidenceStore.retrieve，召回 2 * top_k 份 JD。
- 阶段 2：对每个候选 JD 发起独立 LLM 语义评分。
- 阶段 3：计算 ATS 分数，并按固定公式融合与排序。

混合检索分由候选名次线性归一化到 0-100。LLM 不可用或返回非法结果时，LLM 分使用 ATS 分降级，服务仍可离线运行且不会虚构模型评分。

### LLM Prompt 与批处理

[job_rerank.py](../app/prompts/job_rerank.py) 写入评分范围、分数锚点、禁止臆测、严格 JSON 输出及字段约束。

JobMatcher.rerank_candidates() 的批处理规则：

- 每个请求对应一对简历/JD，避免超长 Prompt 与候选之间串扰。
- 默认每批 5 个候选，批内经 asyncio.gather 并发执行。
- asyncio.Semaphore 默认限制最多 3 个并发模型请求。
- 阻塞式 LangChain 调用通过 asyncio.to_thread 移出事件循环。
- 简历、JD、目标岗位均限制最大长度，避免异常超长输入。

## 兼容性修复

[evidence_store.py](../rag/evidence_store.py) 的 from_jsonl() 会移除旧数据中的 text 字段。该字段是 JobRecord.text 计算属性，不是构造参数；不移除会导致已有 data/jobs.jsonl 无法加载。

## 验证结果

| 命令 | 结果 | 耗时 |
| --- | --- | ---: |
| pytest tests/test_jd_matcher.py -q | 7 passed | 3.29 s |
| 真实库无 LLM 烟测 | Chroma 3000 文档初始化；10 条 JSONL 证据记录加载；召回 6，返回 Top 3 | 19.2 s |
| 服务模块导入检查 | imports-ok | 6.4 s |
| pytest tests -q -m "not integration" | 未完成；命令 64 s 超时且未输出 pytest 阶段结果 | 64.0 s |

真实库烟测 Top 3：

1. Back-end Developer - Java (MJ008602)，综合分 64.2。
2. Back-end Developer - Java (MJ008922)，综合分 59.2。
3. AI Software Engineer，综合分 52.3。

单元测试位于 [test_jd_matcher.py](../tests/test_jd_matcher.py)，覆盖 ATS 三指标、加权公式、无 LLM 降级、LLM 逐候选批处理和模型分数限幅。

## 命令/PowerShell 错误记录

### Windows 控制台 GBK 编码

首次经 PowerShell 管道执行真实检索时，BM25 初始化的 emoji 日志触发：

~~~text
UnicodeEncodeError: 'gbk' codec can't encode character '\U0001f504'
~~~

处理：在该 PowerShell 进程设置 PYTHONIOENCODING=utf-8 后重试。该问题仅影响控制台输出编码，不影响 BM25 或 Chroma 数据。

### JSONL 旧字段兼容性

编码问题处理后发现：

~~~text
TypeError: JobRecord.__init__() got an unexpected keyword argument 'text'
~~~

原因是 data/jobs.jsonl 含历史序列化的 text 字段。已在 EvidenceStore.from_jsonl() 中删除该字段，随后真实库烟测通过。

### ATS 集合口径测试失败

首次测试中，MySQL 同时被技能目录识别为 SQL 与 MySQL，导致 Jaccard 覆盖率得到 16.7 而非预期 20.0。已采用具体技能优先的去重规则；修复后测试全部通过。

### 非集成全量测试超时

执行 pytest tests -q -m "not integration" 时，命令在 64 秒被执行环境终止，未收到 pytest 阶段性输出。Phase 3 专项测试和真实库烟测均已单独通过；既有 RAG/解析测试的全量回归需要在无 60 秒命令上限的终端继续检查。

## 当前限制

- 本地 jobs.jsonl 当前仅有 10 条可序列化 JD 证据；Chroma 向量库已含 3000 文档，实际召回仍使用该库。
- LLM 批处理有离线伪 Agent 测试，但没有调用真实云端模型，避免网络波动或额度消耗被误判为算法正确性。

## 后三项实现

### 岗位匹配 API

[match.py](../app/routers/match.py) 新增 POST /api/v1/match/jobs：

| 表单字段 | 类型 | 约束 |
| --- | --- | --- |
| file | PDF、DOCX 或 DOC | 必填、非空 |
| top_k | 整数 | 1 到 20，默认 10 |
| target_role | 字符串 | 可选，最大 120 字符 |

应用启动时，[main.py](../app/main.py) 在 FastAPI lifespan 中加载 EvidenceStore 和 JobMatcher 到应用状态。接口依次执行简历转换、结构化解析及异步 match_async，返回 MatchResponse。服务未准备好时返回 503；不支持的文件返回 400；解析失败返回 422。

### 前端匹配页

[frontend/main.py](../frontend/main.py) 的“岗位匹配”页面已由骨架替换为完整流程：

1. 上传 PDF/DOCX/DOC 简历。
2. 可选填写期望岗位并选择推荐数量。
3. 调用 [api_client.py](../frontend/utils/api_client.py)。
4. 用 [job_card.py](../frontend/components/job_card.py) 展示岗位、公司、地点、综合分、LLM/ATS/检索子分及技能明细。
5. 下载完整 JSON 匹配结果。

### 验证和评测

新增：

- [test_match_api.py](../tests/test_match_api.py)：multipart 上传、参数范围、错误码、响应模型、未就绪服务。
- [test_matching_evaluation.py](../tests/test_matching_evaluation.py)：Top-K 命中率和 binary nDCG 指标。
- [evaluate_matching.py](../scripts/evaluate_matching.py)：读取人工标注 JSONL，输出 Top-5 命中率与 nDCG@5。

评测标签的一行格式：

~~~json
{
  "resume": {"summary": "...", "technical_skills": ["Python"]},
  "target_role": "后端开发工程师",
  "relevant_evidence_ids": ["jd_xxx"]
}
~~~

脚本默认要求至少 100 条标注样本；样本不足会输出 INSUFFICIENT_LABELS 并以状态码 2 退出。实际评价命令为：

~~~powershell
.venv\Scripts\python.exe scripts\evaluate_matching.py path\to\labels.jsonl --top-k 5
~~~

本轮自动化测试：

| 命令 | 结果 | 耗时 |
| --- | --- | ---: |
| pytest test_match_api.py test_matching_evaluation.py test_jd_matcher.py -q | 14 passed，1 条第三方弃用警告 | 3.58 s |
| 真实 FastAPI HTTP 烟测 | 健康检查 OK，路由已注册，非法文件返回 400 | 约 17.5 s 启动/检查 |

当前可用的验证数据为 5 份无标签 Markdown 测试简历、10 条 JSONL 证据和 3000 条 Chroma 文档，不足以计算人工相关性意义上的 Top-5 命中率或 nDCG，因此尚不能验证“100+ JD，准确率 90%”。

### 本轮 PowerShell 错误记录

Windows PowerShell 5.1 不支持 Invoke-WebRequest 的 Form 参数。首次 HTTP multipart 检查报错：

~~~text
A parameter cannot be found that matches parameter name 'Form'.
~~~

处理：改用系统自带 curl.exe 的 multipart 表单参数。修正后接口返回：

~~~json
{"health_status":"ok","route_registered":true,"invalid_file_status":400}
~~~

启动 Streamlit 后，PowerShell 5.1 的 Invoke-WebRequest 访问首页还出现：

~~~text
Object reference not set to an instance of an object.
~~~

Streamlit 自身日志已显示监听 127.0.0.1:8501；改用 curl.exe 检查返回 HTTP 200，因此该报错记录为 PowerShell 客户端兼容性问题，而非前端启动失败。

## 混合检索分数替换记录（2026-07-31）

原实现通过候选下标线性计算 hybrid_score。现已改为调用 EvidenceStore.retrieve_with_scores，直接携带每个 JobRecord 的原始检索分数进入融合阶段。

由于 RRF 分数和 BGE relevance 分数没有统一的 0-100 标尺，新增了 matcher.py 中的 normalise_retrieval_scores：

- 所有有效分数为非负值时，按当前候选中的最高分归一化到 0-100，保留实际分数比例。
- 分数包含负值时使用 min-max 归一化。
- 非法或全部无效分数安全降为 0。
- 不再使用候选排名生成 hybrid_score。

真实 Chroma 烟测结果：

~~~text
jd_26f252d150386200 raw=0.02972678 normalised=100.0
jd_1b8a25db4534d658 raw=0.02928693 normalised=98.5
jd_63840f1d92cb92b6 raw=0.02862400 normalised=96.3
~~~

上述归一化值与最终 MatchScore.hybrid_score 一致。真实库初始化 3000 个 HybridRetriever 文档耗时约 19.6 秒；无 LLM 匹配烟测成功。

本次还修复了 retriever/bge_reranker.py 中缺少 Document 导入的问题。修复前新进程会报：

~~~text
NameError: name 'Document' is not defined
~~~

修复后后端重新启动成功，health 返回 backend=ok。专项回归测试保持通过：14 passed，1 条 FastAPI/httpx 弃用警告。
