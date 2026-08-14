"""Generate a balanced Chinese synthetic-resume set for matching evaluation.

The output is intentionally synthetic.  It is designed to exercise retrieval
and matching over complete Chinese resumes without collecting personal data.

Example:
    .venv/Scripts/python.exe scripts/generate_synthetic_cn_tech_resumes.py
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_OUTPUT = Path("data/evaluation/synthetic_cn_tech_resumes_200.jsonl")
DEFAULT_MANIFEST = Path("data/evaluation/synthetic_cn_tech_resumes_200.manifest.json")
SAMPLES_PER_ROLE = 5


# 40 detailed positions across software, AI, data, cloud, security, hardware,
# communications and technical product.  The role-specific skills and project
# text are deliberately explicit so they can be used as matching evidence.
ROLE_PROFILES: list[dict[str, Any]] = [
    {"role": "Java后端开发工程师", "category": "软件开发", "major": "计算机科学与技术", "skills": ["Java", "Spring Boot", "MySQL", "Redis", "Kafka", "Linux", "Docker", "Git"], "project": "高并发订单服务", "work": "负责订单创建、库存预占和支付回调接口开发，完成慢查询优化、缓存设计与消息幂等处理", "project_work": "采用 Spring Boot、MySQL、Redis 和 Kafka 构建订单链路，支持限时活动的削峰与异步通知"},
    {"role": "Python后端开发工程师", "category": "软件开发", "major": "软件工程", "skills": ["Python", "FastAPI", "Django", "PostgreSQL", "Redis", "Celery", "Docker", "Linux"], "project": "数据服务开放平台", "work": "开发 RESTful 数据服务、异步任务和权限校验模块，完善接口监控与异常告警", "project_work": "使用 FastAPI、PostgreSQL、Redis 和 Celery 搭建可扩展的数据查询与导出服务"},
    {"role": "Go后端开发工程师", "category": "软件开发", "major": "计算机科学与技术", "skills": ["Go", "Gin", "gRPC", "MySQL", "Redis", "Kafka", "Kubernetes", "Prometheus"], "project": "实时消息网关", "work": "负责网关路由、鉴权、限流和链路追踪，参与服务容量评估与线上故障排查", "project_work": "基于 Go、gRPC、Redis 和 Kafka 构建低延迟消息转发服务，并接入 Prometheus 监控"},
    {"role": "前端开发工程师（Vue）", "category": "软件开发", "major": "软件工程", "skills": ["JavaScript", "TypeScript", "Vue", "Vite", "Pinia", "Element Plus", "HTML", "CSS"], "project": "企业运营管理平台", "work": "实现复杂表单、数据看板和权限路由，推进组件封装、首屏优化与跨浏览器兼容", "project_work": "使用 Vue、TypeScript、Vite 和 Element Plus 开发运营后台，包含订单、报表与权限模块"},
    {"role": "前端开发工程师（React）", "category": "软件开发", "major": "计算机科学与技术", "skills": ["JavaScript", "TypeScript", "React", "Next.js", "Redux", "Ant Design", "HTML", "CSS"], "project": "智能知识检索工作台", "work": "开发检索结果展示、标注交互和可视化页面，优化状态管理与前端性能", "project_work": "基于 React、TypeScript、Next.js 和 Ant Design 搭建知识检索与问答工作台"},
    {"role": "全栈开发工程师", "category": "软件开发", "major": "计算机科学与技术", "skills": ["Python", "JavaScript", "React", "FastAPI", "MySQL", "Redis", "Docker", "Nginx"], "project": "协同任务管理系统", "work": "完成需求拆分、前后端接口设计、部署脚本与日志排障，交付可用的多角色协作功能", "project_work": "采用 React、FastAPI、MySQL、Redis 和 Docker 实现任务流转、通知和数据统计"},
    {"role": "Android开发工程师", "category": "移动开发", "major": "软件工程", "skills": ["Kotlin", "Java", "Android SDK", "Jetpack", "Room", "Retrofit", "SQLite", "Git"], "project": "移动巡检应用", "work": "开发离线表单、定位采集和图片上传功能，处理弱网重试与应用性能优化", "project_work": "使用 Kotlin、Jetpack、Room 和 Retrofit 实现现场巡检、任务同步与问题闭环"},
    {"role": "iOS开发工程师", "category": "移动开发", "major": "计算机科学与技术", "skills": ["Swift", "SwiftUI", "UIKit", "Combine", "Core Data", "RESTful API", "Xcode", "Git"], "project": "健康数据记录应用", "work": "负责界面交互、数据同步和本地缓存模块，完成崩溃监控和发布流程维护", "project_work": "基于 Swift、SwiftUI、Core Data 和 RESTful API 构建健康记录与趋势展示功能"},
    {"role": "软件测试开发工程师", "category": "质量工程", "major": "软件工程", "skills": ["Python", "Pytest", "Selenium", "Appium", "JMeter", "Postman", "Jenkins", "SQL"], "project": "电商质量保障平台", "work": "编写接口、UI 与性能测试用例，建设自动化回归任务并分析线上缺陷根因", "project_work": "使用 Pytest、Selenium、JMeter 和 Jenkins 搭建接口与页面自动化测试流水线"},
    {"role": "嵌入式软件工程师", "category": "嵌入式与物联网", "major": "电子信息工程", "skills": ["C", "C++", "STM32", "FreeRTOS", "UART", "SPI", "I2C", "Git"], "project": "智能传感终端", "work": "负责驱动适配、任务调度和通信协议实现，定位设备功耗、时序与稳定性问题", "project_work": "基于 STM32、FreeRTOS、UART、SPI 和 I2C 开发多传感器采集与上报终端"},
    {"role": "物联网应用工程师", "category": "嵌入式与物联网", "major": "物联网工程", "skills": ["Python", "MQTT", "LoRaWAN", "ESP32", "Node-RED", "InfluxDB", "Docker", "Linux"], "project": "园区能耗监测系统", "work": "接入传感设备与消息平台，建设规则告警、设备管理和时序数据查询能力", "project_work": "使用 ESP32、MQTT、InfluxDB、Node-RED 和 Docker 实现能耗采集、告警和可视化"},
    {"role": "数据开发工程师", "category": "数据工程", "major": "数据科学与大数据技术", "skills": ["Python", "SQL", "Hive", "Spark", "HDFS", "Airflow", "Git", "Linux"], "project": "离线数据仓库", "work": "负责数据接入、分层建模、调度与质量校验，优化大表任务的资源使用与运行时长", "project_work": "基于 Hive、Spark、HDFS 和 Airflow 建设 ODS 至 ADS 的离线数仓链路"},
    {"role": "大数据平台工程师", "category": "数据工程", "major": "计算机科学与技术", "skills": ["Java", "Scala", "Flink", "Kafka", "Spark", "Hadoop", "YARN", "Prometheus"], "project": "实时行为计算平台", "work": "开发流式计算作业并处理数据倾斜、消息积压和任务资源隔离问题", "project_work": "利用 Flink、Kafka、Spark、Hadoop 和 YARN 构建实时行为指标计算与监控平台"},
    {"role": "数据分析师", "category": "数据分析", "major": "统计学", "skills": ["SQL", "Python", "Pandas", "NumPy", "Tableau", "Power BI", "Excel", "A/B测试"], "project": "用户增长分析项目", "work": "完成指标体系设计、漏斗与留存分析，支持实验评估并输出面向业务的分析报告", "project_work": "通过 SQL、Python、Pandas、Tableau 和 A/B 测试分析用户转化、留存与活动效果"},
    {"role": "数据治理工程师", "category": "数据治理", "major": "数据科学与大数据技术", "skills": ["SQL", "Python", "Apache Atlas", "Data Quality", "Hive", "Airflow", "数据建模", "Git"], "project": "企业数据资产治理平台", "work": "梳理数据标准、血缘关系和质量规则，建设异常监测、责任追踪与数据资产目录", "project_work": "使用 SQL、Python、Apache Atlas、Hive、Airflow 和数据建模方法建设元数据管理与数据质量治理能力"},
    {"role": "数据库工程师", "category": "数据工程", "major": "计算机科学与技术", "skills": ["MySQL", "PostgreSQL", "Redis", "SQL", "Linux", "Docker", "Prometheus", "Shell"], "project": "核心数据库稳定性治理", "work": "参与索引优化、备份恢复、主从高可用和容量规划，处理慢查询与锁等待问题", "project_work": "围绕 MySQL、PostgreSQL、Redis、Prometheus 和 Shell 构建数据库监控、备份与巡检方案"},
    {"role": "机器学习工程师", "category": "人工智能", "major": "人工智能", "skills": ["Python", "scikit-learn", "PyTorch", "Pandas", "NumPy", "SQL", "Docker", "MLflow"], "project": "客户流失预测模型", "work": "负责特征工程、模型训练与离线评估，跟进模型版本、效果监控和推理服务部署", "project_work": "使用 Python、Pandas、scikit-learn、PyTorch 和 MLflow 完成流失预测建模与实验管理"},
    {"role": "计算机视觉算法工程师", "category": "人工智能", "major": "人工智能", "skills": ["Python", "PyTorch", "OpenCV", "YOLO", "ONNX", "CUDA", "Docker", "Git"], "project": "工业缺陷检测系统", "work": "参与样本标注、检测模型训练、误检分析和推理加速，迭代模型在复杂光照下的效果", "project_work": "基于 PyTorch、OpenCV、YOLO、ONNX 和 CUDA 实现工业表面缺陷检测与边缘推理"},
    {"role": "自然语言处理算法工程师", "category": "人工智能", "major": "计算机科学与技术", "skills": ["Python", "PyTorch", "Transformers", "BERT", "NER", "RAG", "Elasticsearch", "Docker"], "project": "企业文档问答系统", "work": "负责文本清洗、检索召回、问答评测和提示词迭代，分析模型幻觉与知识覆盖问题", "project_work": "使用 Transformers、BERT、RAG、Elasticsearch 和 PyTorch 构建企业文档检索问答系统"},
    {"role": "推荐算法工程师", "category": "人工智能", "major": "数据科学与大数据技术", "skills": ["Python", "PyTorch", "Spark", "Flink", "Kafka", "SQL", "RecSys", "Docker"], "project": "个性化内容推荐系统", "work": "构建特征处理、召回和排序模型，开展离线指标分析与线上实验效果跟踪", "project_work": "采用 Python、PyTorch、Spark、Flink 和 Kafka 实现多路召回、排序与实时特征处理"},
    {"role": "MLOps工程师", "category": "人工智能平台", "major": "软件工程", "skills": ["Python", "Docker", "Kubernetes", "MLflow", "Kubeflow", "GitLab CI", "Prometheus", "PyTorch"], "project": "机器学习交付平台", "work": "建设训练、评测、模型注册和灰度发布流程，推动模型服务监控与可追溯管理", "project_work": "基于 Kubeflow、MLflow、Kubernetes、GitLab CI 和 Prometheus 搭建模型训练与部署流水线"},
    {"role": "云计算工程师", "category": "云计算", "major": "计算机科学与技术", "skills": ["Linux", "Docker", "Kubernetes", "OpenStack", "Terraform", "Ansible", "Nginx", "Prometheus"], "project": "私有云资源管理平台", "work": "维护计算与网络资源编排，编写自动化交付脚本并支持云上应用容量规划", "project_work": "通过 OpenStack、Terraform、Ansible、Docker 和 Kubernetes 实现资源编排与应用部署"},
    {"role": "DevOps工程师", "category": "云原生运维", "major": "软件工程", "skills": ["Linux", "Docker", "Kubernetes", "Jenkins", "GitLab CI", "Ansible", "Prometheus", "Grafana"], "project": "持续交付与可观测平台", "work": "维护构建发布流水线、环境配置与监控告警，缩短服务发布和故障定位时间", "project_work": "使用 Jenkins、GitLab CI、Docker、Kubernetes、Prometheus 和 Grafana 建设 CI/CD 与可观测平台"},
    {"role": "SRE工程师", "category": "云原生运维", "major": "计算机科学与技术", "skills": ["Linux", "Python", "Kubernetes", "Prometheus", "Grafana", "ELK", "Terraform", "Shell"], "project": "在线服务可靠性治理", "work": "负责服务等级指标、容量压测、故障演练和告警降噪，编写运维自动化工具", "project_work": "依托 Kubernetes、Prometheus、Grafana、ELK、Terraform 和 Python 建设可靠性监控与应急体系"},
    {"role": "网络安全工程师", "category": "网络安全", "major": "网络空间安全", "skills": ["Linux", "Python", "Nmap", "Wireshark", "Burp Suite", "OWASP", "SIEM", "SQL"], "project": "Web安全评估平台", "work": "开展资产梳理、漏洞验证和风险闭环，参与 Web 攻击面监测与安全基线检查", "project_work": "使用 Nmap、Wireshark、Burp Suite、OWASP、SIEM 和 Python 建设安全巡检与漏洞管理流程"},
    {"role": "安全开发工程师", "category": "网络安全", "major": "网络空间安全", "skills": ["Java", "Python", "Spring Boot", "OWASP", "JWT", "OAuth 2.0", "Docker", "Git"], "project": "身份认证与权限中心", "work": "负责登录认证、细粒度授权和审计日志模块，修复常见 Web 安全缺陷", "project_work": "采用 Java、Spring Boot、JWT、OAuth 2.0、Docker 和 OWASP 实践构建统一身份权限服务"},
    {"role": "安全运营工程师", "category": "网络安全", "major": "信息安全", "skills": ["Linux", "Python", "SIEM", "ELK", "Wireshark", "SQL", "Shell", "MITRE ATT&CK"], "project": "安全事件运营中心", "work": "分析告警、处置可疑行为、编写检测规则，并持续优化事件响应流程与报表", "project_work": "基于 SIEM、ELK、MITRE ATT&CK、Python 和 SQL 构建告警关联分析与事件处置流程"},
    {"role": "网络工程师", "category": "网络与通信", "major": "通信工程", "skills": ["TCP/IP", "OSPF", "BGP", "VLAN", "VPN", "Wireshark", "Linux", "Python"], "project": "园区网络升级项目", "work": "参与网络规划、设备配置和链路排障，完成访问控制、冗余设计与网络性能测试", "project_work": "围绕 TCP/IP、OSPF、BGP、VLAN、VPN 和 Wireshark 实施园区网络部署与运维"},
    {"role": "通信算法工程师", "category": "网络与通信", "major": "通信工程", "skills": ["Python", "MATLAB", "C++", "5G", "OFDM", "MIMO", "DSP", "Linux"], "project": "无线链路仿真平台", "work": "进行信道建模、链路仿真和性能分析，验证不同调制编码方案的误码率表现", "project_work": "使用 MATLAB、Python、C++、OFDM、MIMO 和 DSP 完成无线通信链路仿真与算法验证"},
    {"role": "区块链开发工程师", "category": "区块链", "major": "计算机科学与技术", "skills": ["Go", "Solidity", "Hyperledger Fabric", "智能合约", "Docker", "Kubernetes", "RESTful API", "Git"], "project": "供应链溯源平台", "work": "负责链上数据模型、智能合约和服务接口开发，参与节点部署、权限配置与交易异常排查", "project_work": "基于 Go、Solidity、Hyperledger Fabric、Docker、Kubernetes 和 RESTful API 开发供应链溯源与审计模块"},
    {"role": "FPGA开发工程师", "category": "集成电路", "major": "电子信息工程", "skills": ["Verilog", "SystemVerilog", "FPGA", "Vivado", "AXI", "UART", "SPI", "Git"], "project": "高速数据采集板卡", "work": "编写数据采集、缓存和传输逻辑，完成时序约束、仿真验证与上板调试", "project_work": "基于 Verilog、SystemVerilog、Vivado、AXI、UART 和 SPI 开发高速采集与传输模块"},
    {"role": "数字IC设计工程师", "category": "集成电路", "major": "微电子科学与工程", "skills": ["Verilog", "SystemVerilog", "UVM", "SVA", "VCS", "STA", "AXI", "Git"], "project": "RISC-V处理器子系统", "work": "参与 RTL 设计、接口定义、仿真验证和时序分析，排查跨时钟域与功能覆盖问题", "project_work": "采用 Verilog、SystemVerilog、UVM、SVA、VCS、STA 和 AXI 完成处理器子系统设计验证"},
    {"role": "芯片验证工程师", "category": "集成电路", "major": "集成电路设计与集成系统", "skills": ["SystemVerilog", "UVM", "SVA", "VCS", "Verdi", "Python", "AXI", "APB"], "project": "SoC外设验证平台", "work": "搭建可复用验证环境，编写激励、断言和覆盖率分析脚本，定位接口和时序缺陷", "project_work": "使用 SystemVerilog、UVM、SVA、VCS、Verdi、AXI 和 APB 建设 SoC 外设验证平台"},
    {"role": "机器人算法工程师", "category": "智能机器人", "major": "自动化", "skills": ["Python", "C++", "ROS", "SLAM", "OpenCV", "LiDAR", "Linux", "Git"], "project": "室内移动机器人导航", "work": "负责传感器数据处理、定位建图和路径规划调试，优化复杂场景下的导航稳定性", "project_work": "基于 ROS、SLAM、OpenCV、LiDAR、Python 和 C++ 实现移动机器人定位、建图与导航"},
    {"role": "自动驾驶感知工程师", "category": "智能汽车", "major": "车辆工程", "skills": ["Python", "C++", "PyTorch", "OpenCV", "YOLO", "ROS", "CUDA", "Linux"], "project": "道路目标感知模块", "work": "参与多传感器数据处理、目标检测训练和场景回放分析，优化模型推理速度", "project_work": "运用 PyTorch、OpenCV、YOLO、ROS、CUDA 和 C++ 研发道路目标检测与感知评测模块"},
    {"role": "Unity交互开发工程师", "category": "数字内容", "major": "数字媒体技术", "skills": ["C#", "Unity", "Shader", "URP", "Blender", "Git", "OpenXR", "C++"], "project": "虚拟展厅交互系统", "work": "实现三维场景交互、资源加载和性能调优，协同美术完成多终端展示效果", "project_work": "使用 Unity、C#、Shader、URP、Blender 和 OpenXR 开发沉浸式虚拟展厅"},
    {"role": "AR/VR开发工程师", "category": "数字内容", "major": "数字媒体技术", "skills": ["C#", "Unity", "OpenXR", "ARCore", "ARKit", "Shader", "Blender", "Git"], "project": "AR设备运维辅助应用", "work": "开发空间定位、模型叠加和交互引导功能，处理设备适配与实时渲染性能问题", "project_work": "基于 Unity、OpenXR、ARCore、ARKit、Shader 和 Blender 实现增强现实操作引导"},
    {"role": "技术产品经理", "category": "技术产品", "major": "信息管理与信息系统", "skills": ["需求分析", "产品设计", "Axure", "Figma", "SQL", "A/B测试", "数据分析", "敏捷开发"], "project": "企业智能客服产品", "work": "完成用户调研、需求拆解、原型设计与迭代验收，结合数据分析推动功能优化", "project_work": "围绕产品设计、Figma、Axure、SQL、A/B 测试和敏捷开发规划智能客服的知识库与工作台"},
    {"role": "AI产品经理", "category": "技术产品", "major": "人工智能", "skills": ["需求分析", "产品设计", "Figma", "RAG", "LLM", "Python", "SQL", "数据分析"], "project": "大模型知识助手", "work": "定义知识问答场景、评测指标和人工反馈闭环，协同算法与工程团队推进产品落地", "project_work": "将 RAG、LLM、Python、SQL、Figma 和数据分析用于大模型知识助手的需求设计和效果评测"},
    {"role": "解决方案工程师", "category": "技术服务", "major": "计算机科学与技术", "skills": ["云计算", "Docker", "Kubernetes", "Linux", "SQL", "Python", "网络基础", "技术方案"], "project": "行业云上迁移方案", "work": "调研客户业务架构、编写技术方案并支持 PoC 验证，协调交付团队完成上线验收", "project_work": "结合云计算、Docker、Kubernetes、Linux、SQL 和 Python 设计应用迁移、部署和运维方案"},
]

UNIVERSITIES = ["北京信息科技大学", "南京邮电大学", "西安电子科技大学", "杭州电子科技大学", "重庆邮电大学"]
COMPANIES = ["星云科技有限公司", "智联数科有限公司", "云启信息技术有限公司", "远航软件有限公司", "新程智能科技有限公司"]
CERTS = ["全国大学生软件创新竞赛省级奖项", "云原生技术训练营结业", "数据分析实践课程认证", "信息安全基础培训证书", "开源项目协作实践证明"]


def render_resume(profile: dict[str, Any], variant: int, index: int) -> str:
    skills = profile["skills"]
    university = UNIVERSITIES[variant]
    company = COMPANIES[variant]
    year_start = 2018 + (variant % 2)
    grad_year = year_start + 4
    experience = ["1 年实习与项目经验", "2 年项目开发经验", "2 年工程实践经验", "3 年研发与交付经验", "3 年技术项目经验"][variant]
    level = ["熟悉", "掌握", "熟练", "熟练", "深入实践"][variant]
    skill_lines = "\n".join(f"- {skill}：{level}使用" for skill in skills)
    return f"""# {profile['role']}简历（合成测试样本）

## 基本信息

- 候选人编号：CN-TECH-{index:04d}
- 求职意向：{profile['role']}
- 经验概述：{experience}
- 数据声明：本简历为用于系统测试的合成文本，不对应真实自然人。

## 教育背景

**{university}｜{profile['major']}｜本科**  
{year_start} 年 9 月 - {grad_year} 年 6 月

- 主修课程：数据结构、算法设计、计算机网络、数据库系统、软件工程
- 在校实践：参与课程设计、技术社团和项目协作，完成从需求分析到测试交付的实践训练。

## 专业技能

{skill_lines}

## 工作/实习经历

**{company}｜{profile['role']}｜{grad_year} 年 7 月 - 至今**

- {profile['work']}。
- 与产品、测试和运维同学协作推进需求交付，沉淀接口文档、排障记录和自动化脚本。
- 使用 {skills[0]}、{skills[1]}、{skills[2]} 完成核心模块迭代，并通过日志和监控分析问题。

## 项目经历

### {profile['project']}

- 项目描述：{profile['project_work']}。
- 个人职责：负责需求澄清、方案实现、联调测试和上线后的指标跟踪；针对异常场景补充校验、监控和回滚措施。
- 技术要点：{skills[0]}、{skills[1]}、{skills[2]}、{skills[3]}、{skills[4]}。
- 项目成果：完成核心功能交付，改善了处理效率和稳定性，并形成可复用的部署、测试或分析流程。

## 培训与成果

- {CERTS[variant]}。
- 在团队内部进行技术复盘或项目分享，持续学习 {skills[-2]} 和 {skills[-1]} 相关实践。

## 自我评价

具备 {profile['category']} 方向的工程实践基础，能够围绕 {profile['role']} 的业务问题完成分析、开发、测试和协作交付。重视代码质量、文档沉淀与线上问题复盘，期望在真实业务场景中进一步提升技术深度。
""".strip()


def build_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for profile in ROLE_PROFILES:
        for variant in range(SAMPLES_PER_ROLE):
            index = len(records) + 1
            records.append(
                {
                    "id": f"synthetic_cn_tech_resume_{index:04d}",
                    "metadata": {
                        "position": profile["role"],
                        "job_category": profile["category"],
                        "synthetic": True,
                        "language": "zh-CN",
                        "sample_variant": variant + 1,
                        "data_use": "人岗匹配、简历解析与检索测试",
                    },
                    "content": render_resume(profile, variant, index),
                }
            )
    return records


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_manifest(path: Path, records: list[dict[str, Any]]) -> None:
    position_counts = Counter(item["metadata"]["position"] for item in records)
    category_counts = Counter(item["metadata"]["job_category"] for item in records)
    payload = {
        "dataset": "synthetic_cn_tech_resumes_200",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "record_count": len(records),
        "language": "zh-CN",
        "data_nature": "synthetic",
        "notice": "All records are programmatically generated testing samples. They do not represent real people or real employment histories.",
        "sampling": {
            "detailed_position_count": len(position_counts),
            "samples_per_position": SAMPLES_PER_ROLE,
            "position_counts": dict(position_counts),
            "category_counts": dict(category_counts),
        },
        "schema": {"id": "sample id", "metadata": "label and provenance", "content": "complete Chinese synthetic resume in Markdown"},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate balanced Chinese synthetic technology resumes.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()

    records = build_records()
    write_jsonl(args.output, records)
    write_manifest(args.manifest, records)
    print(f"Wrote {len(records)} records to {args.output}")
    print(f"Wrote manifest to {args.manifest}")
    print(f"Detailed positions: {len(ROLE_PROFILES)}; samples per position: {SAMPLES_PER_ROLE}")


if __name__ == "__main__":
    main()
