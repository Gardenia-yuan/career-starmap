# Phase 5：学习资源与技能依赖数据采集工作手册

## 1. 目标与边界

本手册用于扩充学习路径规划模块的技能资源与前置依赖数据，使系统能依据人岗差距给出可解释、可复核、可执行的学习顺序和学习材料。

这项工作直接对应赛题要求中的“针对性改进建议与岗位学习路径规划”，并应满足以下原则：

- 覆盖新一代信息技术岗位：人工智能、大数据、智能系统、物联网，以及支撑这些岗位的后端/云原生能力。
- 资源和依赖关系必须可追溯到来源，不能只由大模型凭常识生成。
- 大模型只负责从已采集证据中归纳候选关系、分组与简介；最终入库前须经过规则校验和人工审核。
- 优先收录免费、长期稳定、公开可访问的资料；付费资源可以作为补充，但必须标注访问条件。

## 2. 本项目的实际数据接口

### 2.1 文件名与读取方式

当前程序读取的是下列两个文件：

| 作用 | 正确路径 | 调度器读取内容 |
|---|---|---|
| 学习资源目录 | `data/learn_path_analysis/learning_resources_evidence.json` | 技能摘要、建议时长和资源列表 |
| 技能依赖 | `data/learn_path_analysis/skill_dependencies_evidence.json` | 技能前置关系与证据 |

当前学习路径代码直接读取上述 JSON 文件，不再读取 TOML 文件。

### 2.2 可直接写入的字段

资源目录的稳定格式如下：

```toml
[skills."FastAPI"]
recommended_hours = 12
summary = "掌握路由、数据校验、依赖注入、异步接口与测试。"

[[skills."FastAPI".resources]]
title = "FastAPI 官方教程"
type = "文档"
url = "https://fastapi.tiangolo.com/zh/"
provider = "FastAPI"
difficulty = "进阶"
estimated_hours = 12
```

依赖目录的稳定格式如下：

```toml
[prerequisites]
"FastAPI" = ["Python", "HTTP协议"]

[clusters]
"Python Web 开发" = ["Python", "HTTP协议", "FastAPI"]
```

调度器把同一技能下的 `resources` 视为替代材料，不会把它们的时长相加；课程时长应写在技能的 `recommended_hours`，资源时长用于给用户参考。

### 2.3 证据不能只留在 TOML

现有依赖 TOML 只能表达“技能 -> 前置技能列表”，不能保存来源、置信度、关系类型和审核人。采集阶段应维护一份证据台账（建议 `docs/Phase5_数据来源台账.csv` 或 JSONL），至少保存：

```text
evidence_id, skill, relation_or_resource, source_name, source_url,
source_type, quoted_evidence, language, accessed_at, license_or_access,
candidate_or_approved, reviewer, notes
```

只有审核通过的内容才同步写入两个 TOML。这样可在比赛答辩中说明“学习路径并非大模型幻觉，而是由可回溯资料约束”。

## 3. 采集优先级

先以 JD 高频技能和现有目录为核心，再扩展岗位覆盖面。每个技能至少收集：

1. 1 个一级来源（官方文档、官方学习路径、标准规范或权威开源项目文档）。
2. 1 个可实践材料（官方教程、实验、交互式课程或高质量开源示例）。
3. 若要新增前置关系，至少应有 1 条明确的前置/推荐学习证据；关键关系优先双来源验证。

推荐分三批推进：

| 批次 | 目标 | 先收录的技能 |
|---|---|---|
| P0：补齐现有链路 | 让已有路径不出现搜索兜底 | Python、SQL、Linux基础、Git、HTTP协议、Django、Flask、PostgreSQL、Redis、Docker、Kubernetes、机器学习基础、深度学习、PyTorch、TensorFlow、自然语言处理 |
| P1：岗位匹配高频扩展 | 覆盖后端、数据和大模型岗位 | FastAPI、Java、Spring Boot、MySQL、MongoDB、Kafka、CI/CD、Nginx、pandas、NumPy、Spark、Flink、Airflow、Transformers、大语言模型、RAG、LangChain、向量数据库、MLOps |
| P2：智能系统/物联网扩展 | 对齐赛题的智能系统、物联网范围 | C/C++、嵌入式 Linux、RTOS、MCU、MQTT、Modbus/CAN、ROS 2、OpenCV、边缘部署、TensorRT/OpenVINO、传感器基础 |

不要一开始追求技能数量。优先把 P0/P1 的依赖链、资源质量与证据闭环做完整，再扩展 P2。

## 4. 可采集的数据源清单

### 4.1 通用开发与后端

| 技能/主题 | 优先来源 | 应采集的信息 |
|---|---|---|
| Python | [Python 官方教程](https://docs.python.org/zh-cn/3/tutorial/)；[Python Packaging User Guide](https://packaging.python.org/) | 基础语法、模块/虚拟环境、包管理、教程章节与建议学习时长 |
| Git | [Pro Git 中文版](https://git-scm.com/book/zh/v2)；[GitHub Skills](https://skills.github.com/) | 提交、分支、合并、远程协作、冲突处理的学习顺序 |
| Linux/Shell | [Linux Journey](https://linuxjourney.com/)；[GNU Bash Manual](https://www.gnu.org/software/bash/manual/) | 文件/权限/进程/网络/Shell 前置关系与练习入口 |
| HTTP、Web API | [MDN HTTP](https://developer.mozilla.org/zh-CN/docs/Web/HTTP)；[MDN Web API](https://developer.mozilla.org/zh-CN/docs/Web/API) | 请求响应、状态码、认证、缓存、REST 概念 |
| FastAPI | [FastAPI 官方教程](https://fastapi.tiangolo.com/zh/) | Python、HTTP 作为前置；路由、Pydantic、依赖注入、异步、测试章节 |
| Django/Flask | [Django 文档](https://docs.djangoproject.com/zh-hans/stable/)；[Flask 文档](https://flask.palletsprojects.com/) | Python 前置；教程、ORM/路由/模板/API 实践材料 |
| Java/Spring Boot | [dev.java Learn](https://dev.java/learn/)；[Spring Guides](https://spring.io/guides) | Java 基础、构建工具、Web/数据访问的阶段划分 |
| Go | [A Tour of Go](https://go.dev/tour/)；[Go 文档](https://go.dev/doc/) | 语法、并发、模块、Web 服务的学习顺序 |
| 数据库 | [PostgreSQL 文档](https://www.postgresql.org/docs/)；[MySQL Reference Manual](https://dev.mysql.com/doc/)；[SQLBolt](https://sqlbolt.com/) | SQL 前置、模式/索引/事务/查询优化、可练习材料 |
| Redis/MongoDB | [Redis 文档](https://redis.io/docs/latest/)；[MongoDB University](https://learn.mongodb.com/) | 数据结构/缓存前置；关系模型与文档模型的适用边界 |
| 消息队列 | [Apache Kafka 文档](https://kafka.apache.org/documentation/)；[RabbitMQ Tutorials](https://www.rabbitmq.com/tutorials) | 消息、生产者/消费者、可靠性；应标为后端/分布式进阶技能 |
| Docker/Kubernetes | [Docker Get Started](https://docs.docker.com/get-started/)；[Kubernetes Basics](https://kubernetes.io/docs/tutorials/kubernetes-basics/) | Linux 基础 -> Docker -> Kubernetes 的明确依赖；容器、网络、卷、部署练习 |
| CI/CD | [GitHub Actions 文档](https://docs.github.com/actions)；[GitLab CI/CD 文档](https://docs.gitlab.com/ci/) | Git 前置、构建/测试/发布流水线、最小可运行示例 |

### 4.2 数据工程与大数据

| 技能/主题 | 优先来源 | 应采集的信息 |
|---|---|---|
| NumPy/pandas | [NumPy Learn](https://numpy.org/learn/)；[pandas Getting Started](https://pandas.pydata.org/docs/getting_started/) | Python 前置、数组/表格数据处理、练习路径 |
| 统计与机器学习 | [scikit-learn User Guide](https://scikit-learn.org/stable/user_guide.html)；[Machine Learning Specialization](https://www.coursera.org/specializations/machine-learning-introduction) | 数学/概率统计（若纳入目录）、数据预处理、监督学习、评估、过拟合 |
| Spark | [Apache Spark 文档](https://spark.apache.org/docs/latest/)；[Databricks Academy](https://www.databricks.com/learn/training/home) | SQL/Python 前置、DataFrame、批处理、调优；免费/注册状态需记录 |
| Flink | [Apache Flink 文档](https://flink.apache.org/what-is-flink/) | 流处理、事件时间、状态管理；Kafka/Spark 的关系需谨慎区分“前置”和“相关” |
| Airflow | [Apache Airflow 文档](https://airflow.apache.org/docs/) | Python、SQL、工作流编排、DAG；适合作为数据工程进阶技能 |
| dbt | [dbt Learn](https://learn.getdbt.com/)；[dbt 文档](https://docs.getdbt.com/) | SQL 前置、数据建模/转换/测试；记录产品免费层变化 |

### 4.3 人工智能、大模型与 MLOps

| 技能/主题 | 优先来源 | 应采集的信息 |
|---|---|---|
| 深度学习 | [动手学深度学习](https://zh.d2l.ai/)；[DeepLearning.AI](https://www.deeplearning.ai/courses/) | 机器学习、Python 为前置；神经网络、优化、正则化、训练流程 |
| PyTorch | [PyTorch Tutorials](https://pytorch.org/tutorials/) | Python、机器学习/深度学习前置；张量、数据加载、训练循环、部署 |
| TensorFlow | [TensorFlow Learn](https://www.tensorflow.org/learn) | Python、机器学习前置；Keras、训练、部署；与 PyTorch 是替代/并列框架，不应互设硬前置 |
| NLP/Transformers | [Hugging Face Course](https://huggingface.co/learn/nlp-course/chapter1/1)；[Transformers 文档](https://huggingface.co/docs/transformers/) | 深度学习、Python 前置；分词、预训练模型、微调、评估 |
| 计算机视觉/OpenCV | [OpenCV 教程](https://docs.opencv.org/)；[PyTorch CV 教程](https://pytorch.org/vision/stable/index.html) | Python、深度学习基础；图像处理、检测/分类、部署 |
| 大语言模型 | [Hugging Face LLM Course](https://huggingface.co/learn/llm-course/)；[Google ML Crash Course](https://developers.google.com/machine-learning/crash-course) | Transformers/深度学习基础；推理、提示、微调、评估与安全 |
| RAG | [LangChain RAG 教程](https://python.langchain.com/docs/tutorials/rag/)；[LlamaIndex 文档](https://docs.llamaindex.ai/) | Python、LLM、向量检索基础；切分、嵌入、检索、生成、评估 |
| LangChain/LangGraph | [LangChain 文档](https://python.langchain.com/docs/)；[LangGraph 文档](https://langchain-ai.github.io/langgraph/) | Python、LLM/RAG 前置；工作流、工具调用、状态管理 |
| 向量数据库 | [Chroma 文档](https://docs.trychroma.com/)；[Milvus 文档](https://milvus.io/docs)；[pgvector](https://github.com/pgvector/pgvector) | 嵌入、相似度检索、索引；资源中应区分产品特定能力与通用向量检索能力 |
| MLOps | [MLflow 文档](https://mlflow.org/docs/latest/)；[Kubeflow 文档](https://www.kubeflow.org/docs/) | Git、Docker、机器学习/深度学习前置；实验追踪、模型注册、流水线、部署 |

### 4.4 智能系统、边缘计算与物联网

| 技能/主题 | 优先来源 | 应采集的信息 |
|---|---|---|
| C/C++ | [Learn C++](https://www.learncpp.com/)；[cppreference](https://en.cppreference.com/) | 语法、内存/并发、构建；面向嵌入式和性能工程的学习边界 |
| 嵌入式 Linux | [Bootlin 培训资料](https://bootlin.com/training/)；[Linux 内核文档](https://docs.kernel.org/) | Linux、C/C++ 前置；交叉编译、设备树、驱动、系统调试 |
| RTOS/MCU | [Zephyr 文档](https://docs.zephyrproject.org/)；[ESP-IDF 文档](https://docs.espressif.com/projects/esp-idf/) | C/C++、硬件基础前置；任务、中断、外设、低功耗 |
| MQTT/工业协议 | [OASIS MQTT 规范](https://mqtt.org/mqtt-specification/)；[HiveMQ MQTT Essentials](https://www.hivemq.com/mqtt-essentials/) | 网络/HTTP 不是 MQTT 的硬前置，但基础网络知识是推荐前置；发布订阅、QoS、安全 |
| ROS 2 | [ROS 2 文档](https://docs.ros.org/) | Python 或 C++、Linux 基础前置；节点、话题、服务、仿真 |
| 边缘 AI | [NVIDIA TensorRT 文档](https://docs.nvidia.com/deeplearning/tensorrt/)；[OpenVINO 文档](https://docs.openvino.ai/) | 深度学习、Python/C++、Linux、模型部署；推理优化与硬件适配 |

### 4.5 补充来源：岗位/技能交叉验证与中文材料

以下来源不应直接决定技术依赖，但可用于“岗位需要哪些技能”和“技能名如何归一化”的交叉验证：

- 本项目 `data/jobs.jsonl`、现有 JD CSV 与知识图谱：确定技能出现频率、岗位覆盖和中文别名。
- [O*NET](https://www.onetonline.org/) 与 [ESCO](https://esco.ec.europa.eu/)：用于岗位—技能词表映射和职业术语交叉验证。
- 企业官方技术博客、云厂商官方学习中心（AWS Skill Builder、Microsoft Learn、Google Cloud Skills Boost）：用于部署/云服务技能的实践资源。
- 中国大学 MOOC、学堂在线、慕课网等：仅作为中文补充资源；采集时确认课程仍可访问、是否免费、是否允许公开链接。
- 开源项目官方示例仓库（GitHub 的官方组织仓库）：用于补充“可实践项目”，不要把个人博客当作唯一依赖证据。

博客、公众号、论坛和搜索摘要仅可用于发现候选资源；关键技术关系必须回到官方文档、标准或系统课程验证。

## 5. 采集与大模型提取流程

### 参考项目可复用的方法

- `gen-mentor` 的资源生成提示明确要求 LLM 基于已提供的 `external_resources` 撰写内容。这一模式适合本项目：先检索和保存来源证据，再让模型抽取结构化候选，禁止“只给技能名就生成依赖”。
- `Resume-Matcher` 的技能目标处理采用“先生成候选、再验证接受/拒绝”的模式。这里可将验证规则迁移为：仅接受能被来源台账或岗位证据支持的技能与依赖，并将被拒绝项留在台账中说明原因。
- 两个项目都不应替代本项目的事实来源；它们提供的是“受证据约束的生成与验证流程”，而官方文档、标准与课程页面才是资源和依赖的实际依据。

### 第一步：建立技能候选清单

1. 从 `data/jobs.jsonl`、`data/raw` 招聘 CSV、`rag/skill_extraction.py` 中提取高频技能和别名。
2. 与现有两个 TOML 的技能名做大小写、中文/英文、简称对齐。
3. 每批只处理 10–20 个技能，避免依赖图一次性膨胀且难以审核。

### 第二步：采集原始证据

对每个技能记录：页面标题、URL、来源类型、更新时间/访问日期、适用水平、明确写出的先修要求、教程模块、是否有练习、许可/付费情况。

网页保存策略：优先记录链接、标题、简短证据摘录和访问时间；不要批量复制或再分发受版权保护的课程正文。对页面结构经常变化的资源，应保存页面截图或摘要哈希作为人工审计证据。

### 第三步：让大模型生成候选结构

给模型的输入必须包括“候选技能名 + 来源链接 + 原文摘录”，不要只提供技能名。建议约束模型输出 JSON：

```json
{
  "skill": "Kubernetes",
  "summary": "一句话学习目标",
  "recommended_hours": 20,
  "resources": [
    {
      "title": "Kubernetes Basics",
      "url": "https://kubernetes.io/docs/tutorials/kubernetes-basics/",
      "type": "文档",
      "provider": "Kubernetes",
      "difficulty": "高级",
      "estimated_hours": 20,
      "evidence_id": "RES-K8S-001"
    }
  ],
  "prerequisites": [
    {
      "skill": "Docker",
      "relation": "hard",
      "evidence_id": "DEP-K8S-001",
      "rationale": "来源明确将容器工作负载作为学习前提。"
    }
  ],
  "cluster": "容器化与编排"
}
```

模型输出中的 `evidence_id` 必须能在台账中找到；没有证据的依赖只能标记为“待人工确认”，不能直接写入 TOML。

### 第四步：人工与规则审核

审核清单：

- 资源 URL 可访问，标题/提供者/语言与页面一致。
- 技能名与现有目录一致；需要改名时同步建立别名映射计划，不能生成重复技能（例如 `K8s` 和 `Kubernetes`）。
- 每个前置关系都有方向：`A -> B` 表示“学习 B 前先学习 A”。
- 不把常见共现误判为硬依赖，例如 PyTorch 与 TensorFlow 是并列框架，不互为前置；Kafka 与 Flink 多数情况下是相关或场景依赖，不必设为硬前置。
- 图中不能出现自环或环；新增关系后用 `LearningPathScheduler` 的拓扑排序测试验证。
- 资源时长与 `recommended_hours` 语义一致；同一技能的多个资源是替代材料，不累加为总时长。
- 不推荐明显过时、失效、付费限制不透明或仅有营销页的资源。

### 第五步：分批写入与回归测试

1. 先更新 `data/learn_path_analysis/learning_resources_evidence.json`，再更新 `data/learn_path_analysis/skill_dependencies_evidence.json`。
2. 使用 `tomllib` 解析两个文件，确保 TOML 语法正确。
3. 运行 `tests/test_learning_planner.py`，特别验证拓扑顺序、已掌握前置技能跳过、资源绑定和未知技能兜底。
4. 对每个新增岗位族准备至少 1 个“缺少目标技能”的简历案例，人工检查推荐顺序和资源是否合理。

## 6. 依赖关系判定准则

将候选关系分为三类，只有“硬前置”和经过审核的“推荐前置”写进当前 `[prerequisites]`：

| 类型 | 含义 | 是否写入当前 TOML | 示例 |
|---|---|---|---|
| 硬前置 | 不掌握前者时，后者的核心教程/实践无法完成 | 是 | Python -> FastAPI；Docker -> Kubernetes |
| 推荐前置 | 能学习后者，但先掌握前者会显著降低学习难度 | 审核后可写入 | SQL -> Airflow；深度学习 -> Transformers |
| 相关/替代 | 常同时出现在岗位中，或实现同一类能力，但不构成学习先后 | 否，保留在台账说明 | PyTorch 与 TensorFlow；Django 与 Flask |

技能组 `[clusters]` 不是依赖边。它只负责让同阶段主题获得可读的标题，例如“AI 基础”“RAG 应用开发”“数据工程基础”。不要因为两个技能在一个 cluster 中就自动添加前置关系。

## 7. 建议的首批交付物

第一轮建议控制在 30–40 个技能、每项 1–3 个资源、每项关键依赖至少一条证据：

1. 补齐现有 16 个技能的第二资源和证据台账。
2. 新增后端链：`FastAPI`、`MySQL`、`Nginx`、`CI/CD`。
3. 新增 AI/RAG 链：`Transformers`、`大语言模型`、`RAG`、`LangChain`、`向量数据库`、`MLOps`。
4. 新增数据工程链：`pandas`、`NumPy`、`Spark`、`Airflow`、`Kafka`。
5. 为“算法工程师”“RAG 工程师”“后端工程师”“数据工程师”各准备一个端到端学习路径回归样例。

完成第一轮后，再按 JD 频率决定是否扩展 Java/Spring Boot、Flink/dbt、ROS 2、MQTT、嵌入式 Linux 等技能。

## 8. 答辩可用的质量说明

可以将以下机制写入项目材料：

> 学习路径的技能顺序和资源绑定由可版本化的 TOML 目录确定；大模型仅在来源证据约束下生成简介和候选关系，不拥有改变拓扑顺序的权限。新增关系经过来源台账、人工审核、无环校验与回归测试后入库，从而降低学习建议的幻觉风险，并支持后续按岗位需求变化进行增量更新。

这与赛题的多源交叉验证、动态更新和能力幻觉防控要求相匹配。
