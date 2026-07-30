# 自动消费者与持续数据采集使用指南

这份指南面向第一次接触消息队列、定时任务和 Docker 的同学。当前已经打通的自动链路是：

```text
公开/授权招聘来源
  → Celery Beat 每分钟检查是否到期
  → Celery Worker 发现并抓取岗位
  → MinIO 保存原始 HTML/JSON
  → PostgreSQL 保存岗位身份、不可变版本和 Outbox 事件
  → Outbox Publisher 每分钟发布到 Redis Stream
  → cleaning-worker 自动消费 cleaning.requested
  → 原有四领域过滤、岗位/技能/职责/场景清洗方法
  → normalized_jds.db 持久化规范化 JD、处理状态和消费者心跳
  → 统一平台“数据管道”页面展示
```

这里的“持续”是受控的定时增量采集，不是毫无间隔地反复抓网页。“持久化”表示停止并
重启容器后 Docker 数据卷仍在，不表示永不删除或自动异地备份。

## 1. 一次启动全部服务

要求电脑已经安装 Docker Desktop。所有命令都在仓库根目录执行。

```bash
cp .env.example .env
```

打开 `.env`，至少确认这两项：

```dotenv
# true 才会访问内置公开来源；false 只启动服务，不主动联网采集
CAREER_ENABLE_PUBLIC_SOURCES=true

# 建议换成自己的长随机字符串；页面控制来源时输入同一个值
CAREER_REVIEW_ADMIN_TOKEN=请替换成高强度随机值
```

启动：

```bash
docker compose --profile full up --build -d
docker compose --profile full ps
```

第一次构建可能较久。`ps` 中 PostgreSQL、Redis、MinIO、Source Hub、平台和消费者应为
running/healthy；`minio-init` 正常完成后显示 exited (0) 也不是故障。

## 2. 最简单的页面操作

1. 打开 <http://localhost:8080>。
2. 点击“05 数据管道”。
3. 若设置了 `CAREER_REVIEW_ADMIN_TOKEN`，在“控制令牌”输入同一值。
4. 来源卡片显示“已启用”后，定时器会自动运行；想马上测试可点“立即运行”。
5. 等待一至数分钟后点“刷新状态”。
6. 看四个数字：规范化 JD、处理成功、等待重试、死信。
7. 页面底部“最近规范化 JD”出现岗位，说明采集到自动清洗已经贯通。
8. “需要处理的消费事件”会列出重试、死信或范围拒绝记录；修复原因后可点“重新清洗”。

页面“停用”会立即写入 Source Hub 数据库，并在环境开关保持 `true` 的普通重启后保留。
要一次性停用全部内置网络来源，把 `CAREER_ENABLE_PUBLIC_SOURCES=false` 后重启；以后再次
改回 `true` 会重新启用这批内置来源。自建来源不受这个内置种子开关影响。

内置公开来源当前是：

| 来源 | 传输方法 | 周期 | 单次上限 |
|---|---|---:|---:|
| Figure AI | Greenhouse 公开 JSON API | 24 小时 | 200 |
| RIVR | Lever 公开 JSON API | 24 小时 | 100 |
| Field AI | Lever 公开 JSON API | 24 小时 | 100 |
| Burro | Lever 公开 JSON API | 24 小时 | 100 |
| Shield AI | Scrapling 读取公开 HTML | 24 小时 | 100 |

单次上限是安全上限，不代表每次一定得到这么多。发现阶段还会按人工智能、大数据、机器人、
嵌入式和物联网等标题词过滤；清洗阶段会再做四领域正文判断。

## 3. 自动消费者到底是什么

Redis Stream 可以理解成一本只追加的“任务流水账”。Source Hub 把新版本的 ID 写入流水账，
`cleaning-worker` 是一直等待任务的程序：

- 它不会把完整 HTML 塞进消息，只接收事件 ID 和原始版本 ID；
- 它通过 Source Hub 内部接口读取已经保存的版本字段；
- 它调用项目原有 `SourceHubCleaningBridge` 和生产词典，不改核心算法；
- 先把结果和事件状态写入 SQLite，再对 Redis 执行 `XACK`；
- 同一 Outbox 事件重复送达时不会重复处理；
- 同一原始版本重新清洗时会覆盖该版本的规范化结果，不新增重复行；
- 临时失败不会 ACK，空闲达到 60 秒后可由消费者重新认领；
- 默认失败 5 次后标为 `dead_letter` 并 ACK，避免坏消息无限阻塞。

消费者不是爬虫。爬虫负责“拿到并保存原始数据”，消费者负责“把已保存的新版数据清洗成
主项目能读的格式”。两者通过 PostgreSQL Outbox 和 Redis Stream 连接。

## 4. 数据分别存在哪里

| 数据 | 存储 | Docker 卷/位置 | 作用 |
|---|---|---|---|
| 原始 HTML/JSON | MinIO | `minio-data`，bucket 默认 `raw-data` | 可追溯原文、内容哈希和重新处理依据 |
| 来源、批次、任务、岗位身份、不可变版本、Outbox | PostgreSQL | `postgres-data` | 采集主账和版本历史 |
| 待发布/待消费消息、Celery 队列 | Redis | `redis-data` | 短期调度与可靠消息传递 |
| 规范化 JD、消费事件、重试次数、消费者心跳 | SQLite | `platform-runtime:/data/runtime/normalized_jds.db` | 平台查询和单机演示持久化 |
| 人工审核记录 | SQLite | `platform-runtime:/data/runtime/reviews.db` | 岗位定义/能力变化审核 |

查看 MinIO 原文可打开 <http://localhost:9001>；账号和密码来自 `.env` 的
`MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY`。不要把 MinIO 管理端口暴露到公网。

正常停止且保留数据：

```bash
docker compose --profile full down
```

再次执行 `up` 会继续使用原来的卷。不要随意运行下面的命令：

```text
docker compose --profile full down -v
```

`-v` 会删除 PostgreSQL、Redis、MinIO、Neo4j 和平台 SQLite 卷；没有备份时无法靠 Git 恢复
采集数据。

## 5. 用接口操作和检查

平台接口都在 <http://localhost:8080/docs>，Source Hub 原始接口在
<http://localhost:8002/docs>。

### 5.1 查看整条管道状态

```bash
curl -fsS http://localhost:8080/api/v1/sources/pipeline/status
```

重点看：

- `source_hub.reachable`：采集 API 是否可达；
- `normalized_store.normalized_jds`：已保存多少个原始版本的规范化结果；
- `events_by_status.processed/retrying/dead_letter/rejected`：消费结果；
- `consumers[].last_seen_at`：消费者最近心跳。

### 5.2 查看来源及其 ID

```bash
curl -fsS 'http://localhost:8080/api/v1/sources/registry?limit=100'
```

控制接口使用数据库里的 `id`，不是 `source_name`。从返回的 `data.items` 找到目标来源的
`id` 后执行：

```bash
SOURCE_ID='把这里替换为来源 id'
CONTROL_TOKEN='与 CAREER_REVIEW_ADMIN_TOKEN 相同'

curl -fsS -X POST \
  -H "X-Review-Token: ${CONTROL_TOKEN}" \
  "http://localhost:8080/api/v1/sources/registry/${SOURCE_ID}/enable"

curl -fsS -X POST \
  -H "X-Review-Token: ${CONTROL_TOKEN}" \
  "http://localhost:8080/api/v1/sources/registry/${SOURCE_ID}/run"

curl -fsS -X POST \
  -H "X-Review-Token: ${CONTROL_TOKEN}" \
  "http://localhost:8080/api/v1/sources/registry/${SOURCE_ID}/disable"
```

如果 Token 留空，则本地演示不会要求该请求头；正式或共享环境不建议留空。

### 5.3 查询规范化结果

```bash
curl -fsS 'http://localhost:8080/api/v1/sources/normalized-jds?limit=20'
curl -fsS 'http://localhost:8080/api/v1/sources/normalized-jds?source_name=field_ai_lever_public&limit=20'
```

查询单个版本：

```bash
RAW_VERSION_ID='从列表中的 raw_job_version_id 复制'
curl -fsS "http://localhost:8080/api/v1/sources/normalized-jds/${RAW_VERSION_ID}"
```

只看需要处理的消费事件：

```bash
curl -fsS 'http://localhost:8080/api/v1/sources/ingestion-events?problem_only=true&limit=20'
```

修复清洗配置后重新处理一个已经抓到的版本，不重新访问外网：

```bash
curl -fsS -X POST \
  -H 'Content-Type: application/json' \
  -H "X-Review-Token: ${CONTROL_TOKEN}" \
  -d "{\"raw_job_version_id\":\"${RAW_VERSION_ID}\"}" \
  http://localhost:8080/api/v1/sources/reprocess
```

## 6. 看日志定位问题

```bash
docker compose --profile full logs -f jd-scheduler
docker compose --profile full logs -f jd-worker
docker compose --profile full logs -f jd-source-hub
docker compose --profile full logs -f cleaning-worker
```

各日志对应：

- `jd-scheduler`：有没有按周期把来源加入队列；
- `jd-worker`：发现、请求、解析、robots、限速和批次结果；
- `jd-source-hub`：来源/版本查询和 API 错误；
- `cleaning-worker`：消息消费、清洗异常类型、重试和死信。

消费者日志只记录事件 ID、尝试次数和错误类型，不应输出完整 JD、密钥或简历。

## 7. 为什么数据不会立刻达到几万条

“有定时器”只解决持续运行，不会凭空增加合法数据源。当前种子是少量公开企业 ATS，实际
岗位总量、符合四领域的标题和岗位变化速度都会限制数量。要形成几万条可用 JD，还需要：

1. 逐站核验并增加更多 Greenhouse/Lever/JSON-LD/Sitemap 公开企业来源；
2. 与国内商业招聘平台取得开放 API、研究数据集或书面授权；
3. 导入来源合法、字段可追溯的历史公开数据；
4. 保留跨日期版本，而不是把重复抓取次数冒充新数据；
5. 统计原始版本、唯一岗位、规范化通过和人工审核通过四个不同口径。

不能通过提高频率、绕过登录/验证码或伪造 User-Agent 来“凑数据量”。这样会引入法律、合规
和可复现风险，也不符合项目本身的采集边界。

## 8. 当前还没有自动接上的部分

自动消费者现在止于“规范化 JD 持久化”。以下仍需要后续任务：

- 按日/周/月快照自动启动新岗位发现与既有岗位能力演化；
- 自动把多来源同岗位证据组送入可信度聚合，而不是只提供单独 API；
- 把规范化 JD 自动批量送入独立 RAG 服务；
- 把人工批准结果通过可回滚任务写入 Neo4j；
- 生产级 PostgreSQL 规范化仓库、备份、监控告警、TLS、账号和角色权限；
- 大规模、长时间、断网/重启/Redis 故障恢复验收。

因此答辩时最准确的说法是：“已实现可运行的定时增量采集和自动清洗持久化链路；岗位演化
与图谱发布仍采用受控离线/人工门禁流程。”
