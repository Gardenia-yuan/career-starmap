# 当前源码分层

- `discovery/`：当前候选发现、职责补证和已有岗位基线；
- `agent_governance/`：当前反证、审核和双通道回流；
- `competition/`：P8冻结事实与展示适配；
- `pipeline/`、`preprocessing/`：JD结构化与技能抽取底座；
- `acquisition/`、`analytics/`、`common/`：数据接入、趋势/能力分析和公共组件。

`pipeline/restored_skill_v33/`是冻结兼容实现，`discovery/llm_workflow.py`是内部兼容组件；它们仍被底座或历史验证引用，但不是团队运行入口。当前脚本白名单见根目录`current_main_chain_manifest.json`。

根目录`career-starmap-agent-jd-data-acquisition/services/jd-source-hub/`是可选输入服务，保持独立边界，不从其旧文档理解当前发现主链。
