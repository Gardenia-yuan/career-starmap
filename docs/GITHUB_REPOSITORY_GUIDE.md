# GitHub 仓库使用与复现指南

## 仓库定位

本仓库保存可复现的工程资产，不保存无法公开或可由代码重算的大体积数据。目标分支为 `candidate-main-pipeline-v1`，工程主流程配置为 `main_pipeline_candidate_v2`。

## 克隆与环境准备

```powershell
git clone -b candidate-main-pipeline-v1 https://github.com/Gardenia-yuan/career-starmap.git
cd career-starmap
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-extraction.txt
```

批量通道使用 `fastembed` 和 `BAAI/bge-small-zh-v1.5`。模型首次准备后保存在本地 `.cache/`，不会提交 Git。

## 本地数据准备

零 LLM 示例默认从以下文件构造跨年输入：

```text
data/raw/人工智能招聘大数据2022.csv
data/raw/人工智能招聘大数据2023.csv
data/raw/人工智能招聘大数据2024.csv
data/raw/人工智能招聘大数据2025.csv
data/raw/人工智能招聘大数据2026.csv
```

这些文件不在 GitHub 中。也可以使用 `jd-source-hub` 导出的 normalization-record JSON/JSONL：

```powershell
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile batch-local `
  --input <career-export.jsonl> `
  --career-source-export `
  --max-records 10 `
  --output-dir outputs\runs\career_smoke
```

超过 10 条必须增加 `--allow-large-run`。超过 5,000 条自动启用流式分块；中断后使用相同输入和输出目录加 `--resume`。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试不需要原始全量数据，也不应访问外部网络。

## 高精度通道

高精度通道需要 `DEEPSEEK_API_KEY`，只允许从本地环境变量读取：

```powershell
$env:DEEPSEEK_API_KEY='<仅在本机设置>'
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile precision `
  --max-records 1 `
  --output-dir outputs\runs\precision_smoke
```

不要把 Key 写入代码、配置、命令日志、截图或提交记录。

## 结果复现原则

- `outputs/` 不提交 Git；运行结果应保存 manifest、输入哈希、字典哈希和模型调用审计。
- 200 条指标是已揭示回归结果，不能表述为未知盲测。
- 新岗位定义和能力变化必须经过人工审核，不能自动修改正式字典。
- 2026 是不完整年度，不能据此输出岗位或能力“删除”强结论。
- GitHub、arXiv、OpenAlex 是趋势旁证，不能计入 JD 招聘频率。

## 多来源采集服务

`career-starmap-agent-jd-data-acquisition/services/jd-source-hub` 可作为受控内网或离线采集层。它不负责岗位、技能和场景语义抽取。

正式公网部署前必须补齐：

- API 鉴权和最小权限；
- TLS、反向代理和网络边界；
- PostgreSQL、Redis、MinIO 的非默认密钥、备份和高可用；
- Docker/Linux 全量离线测试和运行验收；
- 每个来源的访问授权、robots.txt 和服务条款审核；
- 监控、告警、数据保留和删除策略。

## 提交检查

提交前至少执行：

```powershell
git status --short
git diff --check
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

同时确认没有加入以下内容：

- 单文件超过 GitHub 普通仓库限制的大文件；
- 原始招聘数据或未经授权的数据集；
- `.env`、密钥、Cookie、Token；
- `outputs/`、缓存、虚拟环境和临时目录；
- 已被当前字典包取代的重复交付文件。
