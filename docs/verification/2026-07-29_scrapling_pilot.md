# Scrapling 公开来源小样本验证（2026-07-29）

本记录证明“公开网页 → Scrapling → 原文对象 → Source Hub 版本/Outbox → 四领域过滤 → 既有清洗算法”的显式链路实际运行过。它不是多平台规模采集验收，也不代表受限商业招聘平台已经获得授权。

## 运行边界

- 来源：Shield AI 公开 Lever 招聘页 `https://jobs.lever.co/shieldai`
- 传输：Scrapling `AsyncFetcher`，透明 User-Agent
- 合规：先读取 robots.txt；关闭 stealth headers 和浏览器指纹模拟；安全重定向；单并发；不登录、不提交申请、不处理个人信息
- 范围：标题规则只选人工智能、大数据、智能系统、物联网相关岗位
- 原文与清洗结果：保存在忽略提交的 `data/runtime/source_pilot/`
- 运行命令：`services/jd-source-hub/.venv/bin/python scripts/run_scrapling_cleaning_pilot.py --limit 3 --rate-limit 30`

## 实际结果

| 检查项 | 结果 |
|---|---:|
| 列表请求 | HTTP 200 |
| 公开岗位发现数 | 429 |
| 本次筛选/详情抓取 | 3 / 3 |
| 原始页面保存 | 3 个 HTML + 3 个 SHA-256 元数据文件 |
| 不可变 RawJobVersion | 3 |
| Outbox 事件 | 6（每条 created + cleaning.requested） |
| 进入清洗 | 3 |
| 范围过滤拒绝 | 0 |
| 需要人工复核 | 3 |

本次岗位为：

1. `Director of AI Operations & Governance (R5464)`
2. `Director of Business Value from Enterprise AI (R5463)`
3. `Senior Engineer, AI Engineering (R5450)`

每条记录均保留来源 URL、采集时间、原始对象 URI、identity/content hash、RawJob/Version ID 和标准化 JD ID。运行时 `manifest.json` 保存本次准确链接与统计，`candidates.jsonl` 保存采集候选，`normalized_jds.jsonl` 保存清洗输出。

## 验证中发现的问题

| 问题 | 影响 | 当前保护 | 后续改进 |
|---|---|---|---|
| 英文岗位标准化词典覆盖不足 | 两个岗位被归为过泛的“总监”，一个英文标题保持原样 | `review_priority` 为 2 或 3，不自动发布到正式图谱 | 增加英文岗位别名、用 O*NET/ESCO 对齐，并制作人工标注集评估 |
| 一条业务型 AI 岗位没有抽到技能 | 不能直接用于完整能力图谱 | 标记 `no_skill` 与高优先级人工复核 | 扩充业务/治理类 AI 技能词典与职责规则 |
| 当前是单企业单次小样本 | 不能证明“多源”和跨源可信度 | 文档明确不把它当规模验收 | 再选择至少一个 Greenhouse 官方 API 和一个合法国内公开来源，保存同样证据包 |
| 清洗是脚本/API 显式触发 | Redis 事件尚未被根平台自动消费 | Outbox 已可靠生成 `cleaning.requested` | 部署幂等 Redis Streams Cleaning Consumer，成功入库后再 XACK |

## 可复核文件

运行后检查：

```bash
find data/runtime/source_pilot -type f | sort
cat data/runtime/source_pilot/manifest.json
wc -l data/runtime/source_pilot/candidates.jsonl \
  data/runtime/source_pilot/normalized_jds.jsonl \
  data/runtime/source_pilot/rejected.jsonl
```

第三方页面正文和运行时数据不提交 Git；提交的是可重复脚本、离线测试、来源目录和本验证摘要。
