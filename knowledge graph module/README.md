# AI 招聘知识图谱构建与服务平台

基于 2020–2026 年招聘数据的 Neo4j 知识图谱与 FastAPI 查询服务。项目包含数据清洗、技能归一化、关系抽取、流式图导入、分析 API，以及无需单独构建前端的响应式 Dashboard。

当前仓库自带 7 个年度 CSV，原始数据约 69.6 万条。默认构建路径按批处理数据，避免把全部映射结果和数百万条三元组同时留在内存或写入磁盘。

## 先回答 Neo4j 账号和密码问题

本地运行不需要注册 neo4j.com 账号。`neo4j` 是本地数据库的默认用户名，密码由你在创建数据库时设置；项目无法推测一个现有数据库的密码。

- 日志出现 `Neo4j连接成功`，表示这次提供的用户名和密码正确。
- 日志出现 `Neo.ClientError.Security.Unauthorized`，表示数据库在运行，但凭据不匹配。
- Docker 首次创建容器时，`NEO4J_AUTH=neo4j/<password>` 设置初始密码。
- 对已有数据卷再次修改 `NEO4J_AUTH` 通常不会改掉已保存的密码。忘记密码时应按 Neo4j 的密码恢复流程处理，不要直接删除数据卷。
- Neo4j Aura 才需要云端账号；此时还需使用 Aura 提供的 URI、用户名和密码。

密码里有 `!`、`$` 或空格时一定加单引号，例如：

```bash
python main.py --mode build --password '<your-neo4j-password>'
```

命令行密码可能进入 shell 历史或进程列表。长期部署建议使用权限为 `600`、且不提交到 Git 的本地 JSON 配置；直接启动 API 时也可使用环境变量。

## 快速开始

### 1. 安装依赖

推荐 Python 3.10 或 3.11、Neo4j 5.x，以及至少 8 GB 内存。完整数据集还需要为 Neo4j 数据、索引和构建输出预留数 GB 磁盘空间。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 2. 启动 Neo4j

已有 Neo4j 服务时可跳过此步。新建本地 Docker 实例的示例：

```bash
docker run -d \
  --name neo4j-local \
  -p 7474:7474 \
  -p 7687:7687 \
  -e 'NEO4J_AUTH=neo4j/<choose-a-strong-password>' \
  -v neo4j-data:/data \
  neo4j:5
```

可在 <http://localhost:7474> 登录 Neo4j Browser。若主机已安装 `cypher-shell`，也可验证凭据：

```bash
cypher-shell -a bolt://localhost:7687 \
  -u neo4j -p '<your-neo4j-password>' \
  'RETURN 1 AS ok;'
```

### 3. 先做无写入检查

`--dry-run` 会执行数据发现、清洗/复用、映射和关系抽取，但不会连接或修改 Neo4j：

```bash
python main.py --mode build --dry-run --processing-batch-size 10000
```

### 4. 构建图谱

推荐把构建和服务分开运行，便于观察完成状态和重启 API：

```bash
python main.py --mode build \
  --uri bolt://localhost:7687 \
  --username neo4j \
  --password '<your-neo4j-password>'
```

构建使用参数化 `MERGE`，重复执行是幂等的。默认不会清空数据库。只有明确需要删除现有图谱时才使用 `--clear-db`。

### 5. 启动服务

```bash
python main.py --mode serve \
  --password '<your-neo4j-password>' \
  --host 0.0.0.0 \
  --port 8000
```

浏览器访问：

- Dashboard：<http://localhost:8000/dashboard>
- Swagger 交互文档：<http://localhost:8000/docs>
- ReDoc：<http://localhost:8000/redoc>
- 健康检查：<http://localhost:8000/health>
- OpenAPI：<http://localhost:8000/openapi.json>

`0.0.0.0` 是监听地址，不是浏览器目标；本机访问时使用 `localhost`。`--mode all` 会先构建，再在前台启动 API：

```bash
python main.py --mode all --password '<your-neo4j-password>'
```

## 构建模式与大数据策略

### 推荐默认值

```bash
python main.py --mode build \
  --password '<your-neo4j-password>' \
  --processing-batch-size 10000
```

默认行为：

1. 在 `data_dir` 中查找 `*.csv`；默认会递归找到 `data/raw/`。
2. 如果 `output/cleaned_data.json` 存在、非空，且比所有输入 CSV 新，则逐条流式复用它。
3. 否则逐行流式读取 CSV，并按 `processing_batch_size` 分块完成清洗、映射、节点写入、关系抽取和关系写入；单个大文件不会整体载入内存。
4. 映射结果和三元组直接流向 Neo4j，不创建巨大的 `mapped_data.json` 或 `triples.json`。
5. 成功或失败状态写入 `output/build_state.json`，详细日志写入 `logs/knowledge_graph_build.log`。

调节 `--processing-batch-size`：

- 内存紧张时尝试 `2000`–`5000`。
- 默认 `10000` 适合多数机器。
- 更大的批次可能稍快，但会提高 Python 峰值内存。

Neo4j 单次节点和关系事务的批大小分别由配置文件中的 `node_batch_size` 与 `relation_batch_size` 控制，默认均为 `500`。

### 检查点与磁盘取舍

`--save-intermediate` 会保存：

- `output/cleaned_data.json`
- `output/mapped_data.json`
- `output/triples.json`

这便于逐阶段审查和复用，但对 69.6 万条数据会消耗大量磁盘，并让检查点分支占用更多内存。当前语料的清洗 JSON 本身就可能超过 1 GB，映射和三元组文件还会更大。只有确实需要离线检查这些产物时才开启，并先检查：

```bash
df -h .
du -sh data output 2>/dev/null
```

`--force-rebuild` 忽略可复用产物，从原始 CSV 重新处理。它不会自动删除旧文件。

`--include-job-descriptions` 会把完整职位描述写进每个 `Job` 节点。默认关闭，因为描述仍用于技能抽取，但存入图数据库会显著增大数据库与备份体积。

### 模式说明

| 模式 | 行为 |
| --- | --- |
| `build` | 构建图谱并退出；日常推荐 |
| `serve` | 只启动 API |
| `all` | 构建成功后启动 API，进程会持续运行 |
| `clean` | 一次性清洗全部 CSV，并保存清洗 JSON；需要较多内存/磁盘 |
| `import` | 当前与 `build` 使用同一条自动复用流程 |
| `resume` | 当前与 `build` 使用同一条自动复用流程；恢复依据是产物时间戳与幂等写入 |

高级 `--skip-*` 开关只适用于你能保证输入已经满足下一阶段格式的情况。常规构建无需使用。

## 配置

主入口 `main.py` 接受扁平 JSON 配置。优先级是：内置默认值 < JSON 文件 < 显式 CLI 参数。

```json
{
  "neo4j_uri": "bolt://localhost:7687",
  "neo4j_username": "neo4j",
  "neo4j_password": "<your-neo4j-password>",
  "neo4j_database": "neo4j",
  "data_dir": "./data",
  "output_dir": "./output",
  "node_batch_size": 500,
  "relation_batch_size": 500,
  "processing_batch_size": 10000,
  "save_intermediate_artifacts": false,
  "include_job_descriptions": false,
  "api_host": "0.0.0.0",
  "api_port": 8000,
  "api_workers": 1
}
```

```bash
chmod 600 /secure/path/kg-config.json
python main.py --mode build --config /secure/path/kg-config.json
```

`--output-dir` 会同时重定向清洗、映射、三元组和 Cypher 输出路径。可以用下面的命令查看全部 CLI 选项：

```bash
python main.py --help
```

如果直接运行 Uvicorn，API 使用无 `KG_` 前缀的环境变量：

```bash
NEO4J_URI=bolt://localhost:7687 \
NEO4J_USERNAME=neo4j \
NEO4J_PASSWORD='<your-neo4j-password>' \
NEO4J_DATABASE=neo4j \
CORS_ALLOW_ORIGINS='http://localhost:3000' \
uvicorn api.app:app --host 0.0.0.0 --port 8000
```

通过 `python main.py --mode serve` 启动时，主入口会把最终的 CLI/JSON 数据库配置传给 API 子系统。

## 数据输入

CSV 可使用规范英文表头，也可使用项目已支持的中文表头。至少应提供可展示的 `job_name`；要得到完整关系，建议提供公司、地点、学历、经验、发布时间和职位描述。

| 规范字段 | 支持的中文表头 | 用途 |
| --- | --- | --- |
| `ai_keyword` | 人工智能关键词 | 岗位赛道，可包含复合关键词 |
| `company_name` | 企业名称 | 企业节点与发布关系 |
| `job_name` | 招聘岗位 | 岗位展示标题 |
| `city` / `district` | 工作城市 / 工作区域 | 地点节点 |
| `min_salary` / `max_salary` | 最低月薪 / 最高月薪 | 薪资分析 |
| `job_desc` | 职位描述 | 自动抽取已知技能 |
| `skills` | — | 可选的逗号分隔技能或列表 |
| `edu_require` | 学历要求 | 学历节点 |
| `exp_require` | 要求经验 | 经验节点及最低年限 |
| `publish_date` / `publish_year` | 招聘发布日期 / 招聘发布年份 | 时序分析 |
| `end_date` / `end_year` | 招聘结束日期 / 招聘结束年份 | 岗位属性 |
| `recruit_num` | 招聘人数 | 岗位属性 |
| `data_source` | 来源 | 数据溯源 |

加载器自动处理 UTF-8 BOM，并在 UTF-8 失败时尝试常见中文编码。建议保留 `data/raw/` 为不可变原始数据，通过代码中的表头别名适配新来源，而不是批量覆盖原始 CSV。

当最低薪资高于最高薪资时，清洗器会记录 `WARNING` 并交换两者；这是数据修复提示，不会终止构建。

每条招聘记录会基于公司、标题、日期、年份、地点和来源生成稳定 `job_id`/`job_key`。这能避免不同公司或年份的同名岗位被合并。扩展代码时不要再用展示标题作为招聘记录唯一键。

## 图模型

### 节点

| 标签 | 主键 | 说明 |
| --- | --- | --- |
| `Keyword` | `name` | AI 关键词 |
| `Company` | `name` | 企业 |
| `Job` | `name` | 内部稳定 `job_key`；公开标题位于 `title` |
| `WorkPlace` | `name` | `城市-区域`，无城市区域时回退地址 |
| `Education` | `name` | 学历要求 |
| `Experience` | `name` | 经验要求 |
| `Skill` | `name` | 标准化技能 |

### 关系

```text
(Job)-[:RELEVANT_KEYWORD]->(Keyword)
(Company)-[:RELEASE_JOB]->(Job)
(Job)-[:WORK_AT]->(WorkPlace)
(Job)-[:NEED_EDUCATION]->(Education)
(Job)-[:NEED_EXPERIENCE]->(Experience)
(Job)-[:REQUIRES]->(Skill)
```

索引和唯一约束在构建开始时以 `IF NOT EXISTS` 创建。Neo4j 输出 `index or constraint already exists` 是幂等 Schema 的正常信息，不是错误。

## API 使用

Dashboard 提供岗位技能、技能趋势、全图搜索、岗位薪资和城市排名五类常用入口，并包含数据库状态、加载、空结果、限流、超时和重试反馈。完整的 40+ 接口和请求模型以 `/docs` 中的 OpenAPI 定义为准。

```bash
curl -s http://localhost:8000/health
curl -s 'http://localhost:8000/skill/Python/trend'
curl -s 'http://localhost:8000/search?keyword=Python&limit=10'
curl -s 'http://localhost:8000/skills/top/2026?limit=10'
```

成功响应统一为：

```json
{
  "code": 200,
  "message": "success",
  "data": {},
  "timestamp": "2026-07-22T00:00:00"
}
```

常见状态码：

- `422`：参数校验失败。
- `429`：单进程开发限流器默认每客户端每分钟 100 次（`/health` 除外）。
- `500`：查询执行失败。
- `503`：Neo4j 未连接；健康接口仍可返回降级状态。

查询 API 在数据库恢复后会节流尝试重连。多进程部署时，每个 worker 都有独立缓存和限流状态；需要全局限流或共享缓存时应接入 Redis、网关等外部组件。

## 代码结构与扩展方式

```text
main.py                         CLI、流式构建编排、状态与服务启动
data_processing/
  data_cleaning.py             表头适配、清洗、技能提取、稳定岗位身份
  entity_mapping.py            实体和同义词归一化
  relation_extraction.py       六类关系的流式三元组抽取
graph_builder/
  build_nodes.py               实体 Schema 与批量节点 MERGE
  build_relations.py           关系 Schema、校验和批量关系 MERGE
  neo4j_connector.py           连接、事务、索引/约束、统计
query/
  cypher_templates.py          参数化业务查询模板
  query_service.py             缓存、错误边界和业务方法
api/app.py                     FastAPI 路由、校验、Dashboard、中间件
schema/schema_definition.py    独立 Schema 定义与验证工具
utils/config.py                可复用的分层配置工具
tests/                         回归、映射抽取、图构建、API/查询测试
```

### 接入新的 CSV 来源

1. 在 `CSVDataLoader.FIELD_ALIASES` 增加来源表头到规范字段的映射。
2. 为新增格式添加一条清洗回归测试。
3. 用小样本执行 `--dry-run`，检查清洗统计和抽取关系分布。
4. 不改变稳定岗位身份所依赖字段的语义；否则同一数据重跑可能生成新岗位节点。

### 扩展技能词典

- 大小写及常见写法：`SkillNormalizer.CASE_NORMALIZATION`。
- 同义词：`SkillNormalizer.SYNONYM_MAPPING`。
- 正则版本变体：`SkillNormalizer.VARIANT_MAPPING`。
- 也可在定制入口中调用 `SkillNormalizer.load_mappings_from_file()` 加载 JSON 映射。

修改后应测试“长词优先”和词边界，例如 `JavaScript` 不应被截断成 `Java`。

### 增加查询接口

1. 在 `query/cypher_templates.py` 添加完全参数化的 Cypher。
2. 在 `query/query_service.py` 添加业务方法与结果解析。
3. 在 `api/app.py` 添加带 Pydantic/FastAPI 约束的路由。
4. 在 `tests/test_query_api_regressions.py` 覆盖正常、空结果、非法参数和数据库错误。
5. 对 Neo4j 5 使用 `EXPLAIN` 验证每个查询分支。

### 增加实体或关系类型

需要同步更新抽取定义、`build_nodes.py`/`build_relations.py` Schema、连接器索引或约束、查询模板与测试。标签和关系类型属于受信任的代码常量；外部输入只通过 Cypher 参数传递。

## 测试与发布前检查

```bash
python -m unittest discover -s tests -v
python -m compileall -q main.py api data_processing graph_builder query schema utils
```

建议上线前按顺序执行：

1. 小样本 `--dry-run`。
2. 测试库实际导入并查询 `/health`、`/graph/stats`。
3. 检查磁盘余量、Neo4j 备份与 JVM 内存。
4. 设置明确的 `CORS_ALLOW_ORIGINS`；不要在公网直接暴露 Neo4j 的 7474/7687 端口。
5. 由反向代理提供 TLS、认证和全局限流。

## 故障排查

### `Neo.ClientError.Security.Unauthorized`

Neo4j 已响应，但用户名或密码错误。确认你连接的是预期实例/数据卷，使用 Neo4j Browser 或 `cypher-shell` 验证同一组凭据。密码有特殊字符时加单引号。不要把项目默认示例密码当作数据库真实密码。

### `Connection refused` 或超时

```bash
docker ps --filter name=neo4j
docker logs --tail 100 neo4j-local
```

确认 Bolt 端口为 `7687`、URI 为 `bolt://localhost:7687`，且容器健康。如果应用在另一个容器内，`localhost` 指向应用容器自身，应改用 Neo4j 服务名。

### 大量 `index or constraint already exists`

这是信息通知。构建器会重复执行幂等 Schema 语句，已有索引/约束无需重建。

### 大量“薪资异常”警告

源数据的上下限可能颠倒。清洗器会交换上下限后继续。若比例异常高，应抽样检查数据源的单位和列映射，而不是直接删除记录。

### 内存不足

降低流式批次并保持中间产物关闭：

```bash
python main.py --mode build \
  --password '<your-neo4j-password>' \
  --processing-batch-size 2000
```

不要同时使用 `--save-intermediate` 或 `--include-job-descriptions`。如果 Neo4j 自身内存不足，另行调整容器/JVM 内存限制。

### 磁盘不足

先用 `df -h .`、`du -sh output/*` 和 `docker system df` 判断是中间产物、容器日志还是 Neo4j 数据卷增长。不要直接执行 `docker system prune`，也不要在未备份时删除 Neo4j 数据卷。确认不再需要的 `mapped_data.json`、`triples.json` 或可重建的清洗检查点可以释放空间；中断构建后已提交的小批事务仍然有效，修复空间问题后可幂等重跑。

如果 Neo4j 日志已经出现 `No space left on device` 或数据库进入 `critical error`，应先释放足够空间，再重启 Neo4j 并检查恢复日志，最后运行 `/health` 和 `/graph/stats`。`--clear-db` 会删除图中现有节点和关系，不能作为常规磁盘清理手段。

### API 在线但查询返回 `503`

查看 `/health` 的 `data.database`。确认服务启动时使用了与构建相同的 URI、用户名、密码和数据库名。`main.py --mode serve` 接受这些 CLI/JSON 参数；直接 Uvicorn 则读取 `NEO4J_URI`、`NEO4J_USERNAME`、`NEO4J_PASSWORD` 和 `NEO4J_DATABASE`。

## License

项目原始许可证声明为 MIT；发布或分发前请确认仓库中包含对应的许可证文件。
