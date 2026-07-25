# 离线闭环演示

该目录用于验证接口，不作为竞赛准确率证据。运行：

```bash
uv run python scripts/run_system_demo.py
```

输出包含结构化简历、匹配诊断、学习路径和岗位定义图谱预览。示例中的
`Kubernetes` 为待审核能力，必须同时满足两个约束：不进入正式匹配评分，也只
生成 `CANDIDATE_REQUIRES` 图关系。
