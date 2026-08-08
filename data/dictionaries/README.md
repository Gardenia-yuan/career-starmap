# 字典版本库

> 更新日期：2026-08-08

业务代码应通过 `registry.json` 或当前主配置读取字典，不要从输出目录或文件名猜测“最新版本”。

## 当前别名

| 别名 | 指向 | 说明 |
|---|---|---|
| `engineering_main` | `main_pipeline_candidate_v2` | 当前工程主流程 |
| `production` / `formal` | `v3_frozen` | 历史生产兼容口径，尚未切换 |
| `candidate` | `v5.3_candidate` | 历史候选谱系入口 |
| `legacy_candidate` | `v4_pro_candidate` | 旧候选兼容入口 |

## 当前 V2 工程字典

`versions/main_pipeline_candidate_v2/` 是唯一日常工程入口：

- 岗位：V1.6 boundary-gold-aligned，126 个标准岗位；
- 技能：人工审核应用版物化包，折叠同名项后 5,897 个标准技能；
- 场景：JD 场景完结版，49 个标准场景；
- 职责：V5.3 兼容资产，213 类，默认不进入主流程。

`main_pipeline_candidate_v1` 及 V0—V5.4 仍保留在 `versions/`，因为 registry 哈希校验、继承链审计和历史回测会读取它们。它们不是当前运行入口，不建议仅为目录观感搬出版本库。
