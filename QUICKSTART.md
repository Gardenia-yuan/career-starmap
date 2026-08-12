# Career Starmap Quick Start

## 1. 环境

Windows PowerShell，Python 3.11+。推荐使用仓库内 `.venv`：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-extraction.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
```

比赛图表重建还需要：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-visualization.txt
```

## 2. 五分钟理解项目

依次阅读：

1. `README.md`
2. `docs/00_project_overview.md`
3. `docs/01_system_architecture.md`
4. `competition_assets/cases/aidd_case.md`
5. `docs/14_project_status.md`

## 3. 最小验证

不需要原始 JD 或外部 API：

```powershell
.\.venv\Scripts\python.exe -m pytest --basetemp=.pytest_tmp_quickstart `
  tests/test_p8_competition_evidence.py `
  tests/test_p8_competition_delivery.py -q
```

GitHub export 中运行：

```powershell
python scripts/run_github_smoke.py
```

## 4. 查看比赛材料

- 冻结事实源：`outputs/p8_competition_evidence_v1/`
- 最终图表：`competition_assets/figures/`
- AIDD 案例：`competition_assets/cases/aidd_case.md`
- 编译器案例：`competition_assets/cases/compiler_case.md`
- PPT 交接：`handoff/ppt/`
- 视频交接：`handoff/video/`
- 答辩交接：`handoff/defense/`

## 5. 重建最终交付

```powershell
.\.venv\Scripts\python.exe scripts/build_p8_competition_delivery.py
```

该命令只读取冻结结果并生成文档、图表、GitHub export 和验收清单，不调用外部 API/LLM，不写正式字典或正式图谱。

## 6. 主链运行边界

完整发现重放入口为 `scripts/run_discovery_phase0_to4.py`，Phase 5–7 分别有对应脚本。完整运行依赖未随仓库发布的合法本地 JD 数据和冻结语义证据；不要用受限评测集作为业务输入。

高精度抽取配置可能触发付费外部模型，比赛交付和 GitHub smoke 不需要它。未经授权不要配置或调用付费 API。
