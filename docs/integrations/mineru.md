# MinerU 简历文档解析接入

本项目把 MinerU 作为**可选的独立文档解析服务**，只增强 PDF/DOCX 到正文的转换。
技能、学历、经验抽取以及人岗匹配仍使用 Career StarMap 原有方法。没有配置
`CAREER_MINERU_API_URL` 时，行为与原版本一致。

## 版本与依据

本适配器按 MinerU `3.4.4`、提交
[`79d6d8d`](https://github.com/opendatalab/MinerU/commit/79d6d8d79fb8f3ddba5cc34c07a16f0ec36f56c7)
审阅。官方文档说明 MinerU 支持 PDF、扫描件、DOCX、多栏布局、表格、OCR，以及
`POST /file_parse`、`POST /tasks` 等 API：

- [MinerU 仓库](https://github.com/opendatalab/MinerU)
- [快速使用](https://github.com/opendatalab/MinerU/blob/79d6d8d79fb8f3ddba5cc34c07a16f0ec36f56c7/docs/zh/usage/quick_usage.md)
- [API 表单定义](https://github.com/opendatalab/MinerU/blob/79d6d8d79fb8f3ddba5cc34c07a16f0ec36f56c7/mineru/cli/api_request.py)
- [同步 API 返回实现](https://github.com/opendatalab/MinerU/blob/79d6d8d79fb8f3ddba5cc34c07a16f0ec36f56c7/mineru/cli/fast_api.py)
- [输出文件说明](https://github.com/opendatalab/MinerU/blob/79d6d8d79fb8f3ddba5cc34c07a16f0ec36f56c7/docs/zh/reference/output_files.md)

仓库没有复制 MinerU 源码或模型。`src/resume/extractors.py` 只调用其公开 HTTP API。
平台没有锁定或自动安装 MinerU 服务端镜像；部署时应固定到上述版本/提交，升级后重新跑
协议测试和真实样本冒烟测试，不能把当前模拟测试当成任意未来版本的兼容保证。

## 推荐部署

按 MinerU 官方文档在独立 Python 环境或独立容器中安装模型和运行时，然后启动：

```bash
mineru-api --host 127.0.0.1 --port 8003
curl http://127.0.0.1:8003/health
```

原生运行 Career StarMap 时：

```bash
export CAREER_MINERU_API_URL=http://127.0.0.1:8003
export CAREER_MINERU_BACKEND=pipeline
export CAREER_MINERU_REQUIRED=false
uv run uvicorn src.platform.api:app --host 127.0.0.1 --port 8080
```

若 Career StarMap 在 Docker Desktop 中、MinerU 在宿主机运行，可以在 `.env` 中使用：

```dotenv
CAREER_MINERU_API_URL=http://host.docker.internal:8003
```

如果两个服务在同一个受信任 Docker 网络中，可以使用
`http://mineru-api:8000`。平台镜像不安装 MinerU、PyTorch 或模型，避免把轻量 API
变成大模型镜像。

## 请求策略

平台只对通过本地大小/格式/页数安全检查的 PDF 和 DOCX 调用 MinerU，并固定：

- `parse_method=auto`；
- 默认 `backend=pipeline`，作为通用解析与 OCR 的固定验收基线；
- `formula_enable=false`、`table_enable=true`、`image_analysis=false`；
- 返回 Markdown 与 content list，不返回图片或原文件；
- PDF 最多处理第 0—49 页；
- 响应上限 16 MB，不跟随 HTTP 重定向；
- 上传给 MinerU 时使用 `resume.pdf` / `resume.docx` 中性文件名，并禁止读取
  `HTTP_PROXY` / `HTTPS_PROXY` 等环境代理；
- 每个 API 进程最多同时执行 4 个文件解析任务；等待槽位超过 1 秒返回 `429`，单次
  平台调用超过 `max(40, CAREER_MINERU_TIMEOUT_SECONDS + 10)` 秒返回 `504`。超时后
  底层线程释放前仍占用原槽位，避免慢任务继续无界堆积。

MinerU 成功时，其 Markdown/content list 进入原有 `ResumeParser.parse_text()`；服务超时、
错误或返回空正文时，默认回退到内置 `pypdf`/DOCX 解析器，并在 `warnings` 中标记。
设置 `CAREER_MINERU_REQUIRED=true` 可以禁止回退，但比赛现场不建议这样配置。

简历画像契约版本为 `1.1`。API 返回的 `document_parser` 为 `builtin` 或
`mineru`，`document_parser_status` 为 `builtin`、`enhanced` 或 `fallback`，
因此可以直接统计调用成功率和回退率；`document_parser_version` 在上游响应提供版本号
时一并记录。

平台 `/health` 中的 `resume_document_parser` 只表示已配置的解析器；内置解析器的
`resume_document_parser_ready=true`，MinerU 未主动探测时该值为 `null`。真实可用性应
另查 MinerU `/health`，并以一次不含个人信息的冒烟文件验证。

## 配置变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `CAREER_MINERU_API_URL` | 空 | 空值完全禁用 MinerU |
| `CAREER_MINERU_BACKEND` | `pipeline` | 允许 `pipeline`、`hybrid-engine`、`vlm-engine` |
| `CAREER_MINERU_EFFORT` | `medium` | Hybrid 的解析强度 |
| `CAREER_MINERU_TIMEOUT_SECONDS` | `120` | HTTP 连接/读写各阶段超时，最大 3600 秒；平台另加 10 秒形成请求墙钟上限（最低 40 秒） |
| `CAREER_MINERU_REQUIRED` | `false` | 失败时是否禁止内置解析回退 |
| `CAREER_MINERU_ALLOW_REMOTE` | `false` | 是否允许向公网主机发送简历 |

默认只允许回环地址、私有 IP，以及明确的内部别名 `mineru`、`mineru-api` 和
`host.docker.internal`；这些别名必须由受控网络解析。如确需公网服务，必须先完成用户
授权、供应商数据处理、存储期限、
跨境传输和删除机制审查，再显式启用 `CAREER_MINERU_ALLOW_REMOTE=true`；公网地址必须
使用 HTTPS，云主机 metadata/link-local 地址不在默认允许范围内。

## 隐私、许可和验收边界

MinerU API 会收到完整 PDF/DOCX；`return_original_file=false` 只控制响应，不代表
服务端不落盘。按上述固定提交的官方说明，同步接口也会进入任务管理器，输出目录默认
`./output`，完成或失败任务默认保留 24 小时。部署时必须使用受控私有实例，限制目录
访问，并依据组织政策设置 `MINERU_API_TASK_RETENTION_SECONDS` 与
`MINERU_API_TASK_CLEANUP_INTERVAL_SECONDS`。在本适配器审阅的 3.4.4 实现中可从
`/health` 核验这两个生效值；升级后应重新核对接口。不得把真实简历发往未审核的在线
Demo。

MinerU 当前使用基于 Apache 2.0 并带附加条款的 MinerU Open Source License；向第三方
提供在线服务时要求显著标明使用 MinerU，且达到其商业门槛时需另取许可。项目页面和
本文已作归属说明，部署方仍应审阅
[完整许可证](https://github.com/opendatalab/MinerU/blob/79d6d8d79fb8f3ddba5cc34c07a16f0ec36f56c7/LICENSE.md)。

引入 MinerU 只解决版面恢复/OCR，不会自动把简历技能或匹配准确率提升到 90%。最终
必须按 `docs/competition/TEST_PLAN.md` 分别报告内置解析、MinerU pipeline 和可选
hybrid 的文件成功率、正文质量、技能 F1、学历/经验准确率、延迟和失败回退率。
