# 提交级可重复测试数据

运行：

```bash
uv run python scripts/build_submission_evidence.py
```

该命令固定生成三套逐条输入/预期输出与汇总报告：

- `jd_regression_cases.jsonl`：200 条已有人工开发标注 JD，满足题面“至少 100 条 JD 及测试用例”的数量要求；
- `resume_regression_cases.jsonl`：100 条不含个人信息的合成解析契约用例；
- `matching_regression_cases.jsonl`：300 条合成人岗三档配对用例；
- `validation_report.json`：本次冻结代码的可重复指标和口径边界。

这批 JD 参与过字典诊断，不是独立盲测；简历和配对是合成契约回归，也不是授权真实数据的人工金标准。因此，本目录用于证明用例数量、接口可测试性和工程回归，不把结果包装成题面要求的三项真实准确率结论。
