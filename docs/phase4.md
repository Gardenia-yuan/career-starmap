# Phase 4: 人岗差距分析（前三项）

更新时间：2026-07-31

## 完成范围

本次完成 Phase 4 的前三项：

1. 移植 SkillRequirementMapper Agent。
2. 移植 SkillGapIdentifier Agent。
3. 实现 gap_analyzer 服务编排。

差距分析 API、前端雷达图和差距详情页不在本次范围内。

## 双 Agent 数据流

    ResumeData + target_role
        -> EvidenceStore.retrieve(target_role, k=5)
        -> JD evidence context
        -> SkillRequirementMapper
        -> SkillRequirements
        -> SkillGapIdentifier
        -> SkillGaps
        -> GapAnalysisResponse

### SkillRequirementMapper

[skill_requirement_mapper.py](../app/agents/skill_requirement_mapper.py) 复用 gen-mentor 的 Agent 分层方式，从目标岗位和召回 JD 中提取结构化 SkillRequirements。

- 使用现有 BaseAgent 和 skill_gap Prompt。
- 输出限制为最多 10 项去重技能。
- 通过 SkillRequirements Pydantic 模型校验 required_level。
- 去除空名称和大小写重复名称。

### SkillGapIdentifier

[skill_gap_identifier.py](../app/agents/skill_gap_identifier.py) 将 ResumeData 与 SkillRequirements 交给 LLM，推断每项技能的当前水平。

服务端会对 Agent 原始输出进行二次一致性处理：

- 每一项岗位技能必须在最终结果中出现。
- 以 Mapper 的技能名称和 required_level 为准，忽略模型伪造或额外技能。
- 根据 current_level 和 required_level 重新计算 is_gap。
- 模型漏项时补为 unlearned、low confidence，并标记为差距。

因此，模型输出不能改变岗位要求，也不会因漏项导致差距分析不完整。

### GapAnalyzer

[gap_analyzer.py](../app/services/gap_analyzer.py) 编排目标 JD 检索、需求映射和差距识别，返回 GapAnalysisResponse。

如果调用方提供 EvidenceStore，服务对 target_role 召回前 5 份 JD，将岗位名、公司和职位描述组成证据上下文；若调用方直接提供 target_job_description，则优先使用该描述。

overall_match_rate 是等级感知的平均匹配率：

    mean(min(current_level / required_level, 1)) * 100

等级映射为 unlearned=0、beginner=1、intermediate=2、advanced=3。这样“中级对高级”计为 66.7%，而不是简单按是否有差距计为 0。

## 测试

新增 [test_gap_analyzer.py](../tests/test_gap_analyzer.py)，全部使用伪 Agent，不调用云端 LLM。

| 验证项 | 结果 |
| --- | --- |
| JD 证据传给 Mapper | 通过 |
| 技能去重和最多 10 项限制 | 通过 |
| 模型漏项和 is_gap 不一致修正 | 通过 |
| 总体匹配率计算和空目标岗位校验 | 通过 |

命令：

~~~powershell
.venv\Scripts\python.exe -m pytest tests\test_gap_analyzer.py -q
~~~

结果：4 passed，3.45 秒。

## 命令错误记录

首次运行测试时，执行环境 30 秒命令上限触发，同时 pytest 写标准输出报：

~~~text
OSError: [Errno 22] Invalid argument
~~~

设置 PYTHONIOENCODING=utf-8 并用 60 秒上限重试后，测试正常通过。该错误未复现为代码断言失败。

## 当前限制

- 尚未调用真实 LLM，因此尚未对真实模型的技能提取质量做人工标注评估。

## 后两项实现

### 差距分析 API

[analysis.py](../app/routers/analysis.py) 新增 POST /api/v1/analyze/gap：

| 表单字段 | 类型 | 约束 |
| --- | --- | --- |
| file | PDF、DOCX 或 DOC | 必填、非空 |
| target_role | 字符串 | 必填，1 到 120 字符 |
| target_job_description | 字符串 | 可选，最多 16000 字符 |

接口复用 Phase 2 的简历转换与结构化解析，并在工作线程中执行同步的 GapAnalyzer。应用启动时，main.py 使用同一份 EvidenceStore 初始化 GapAnalyzer，因此 JD 检索与岗位匹配共用数据源。

异常响应：

- 不支持的文件类型或空目标岗位：400 或 422。
- GapAnalyzer 尚未初始化：503。
- 简历转换、解析或 Agent 分析失败：422。

### 前端差距分析页

[gap_analysis.py](../frontend/pages/gap_analysis.py) 已替换原有骨架页，提供：

1. PDF、DOCX、DOC 简历上传。
2. 必填的期望岗位输入与可选的详细岗位描述。
3. 总体匹配率、核心技能数和待提升技能数。
4. 基于 Altair 的岗位要求/当前水平双轮廓雷达图。
5. 技能、要求等级、当前等级、差距、依据和置信度表格。
6. 原始 GapAnalysisResponse 的 JSON 下载。

雷达图由 [gap_chart.py](../frontend/components/gap_chart.py) 生成。由于项目未安装 Plotly，使用已存在的 Altair 绘制闭合能力轮廓，不新增依赖。

### 验证

新增：

- [test_analysis_api.py](../tests/test_analysis_api.py)：上传、目标岗位、可选 JD 描述、错误码和 503。
- [test_gap_chart.py](../tests/test_gap_chart.py)：雷达图的两条闭合能力轮廓及空数据。

联合回归：

~~~powershell
.venv\Scripts\python.exe -m pytest tests\test_gap_analyzer.py tests\test_analysis_api.py tests\test_gap_chart.py tests\test_jd_matcher.py tests\test_match_api.py -q
~~~

结果：24 passed，1 条 FastAPI/httpx 第三方弃用警告，4.91 秒。

运行验证：

~~~text
backend=ok
gap_route=True
frontend=200
~~~

可访问地址：

- 后端文档：http://127.0.0.1:8000/docs
- 前端页面：http://127.0.0.1:8501

## EvidenceStore 单例化（2026-07-31）

app/main.py 的启动流程已调整为：

1. 调用一次 EvidenceStore.from_jsonl。
2. 保存结果到 app.state.evidence_store。
3. 将同一对象传入 JobMatcher。
4. 将同一对象传入 GapAnalyzer。

这样 Chroma、BM25 和 JD 数据只在进程启动时初始化一次。新增 [test_app_lifespan.py](../tests/test_app_lifespan.py) 验证 JSONL 加载仅发生一次，且三个引用的对象身份一致。

验证命令：

~~~powershell
.venv\Scripts\python.exe -m pytest tests\test_app_lifespan.py tests\test_match_api.py tests\test_analysis_api.py -q
~~~

结果：9 passed，1 条 FastAPI/httpx 第三方弃用警告，4.18 秒。后端重启后 health 返回 ok。
