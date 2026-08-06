# 字典版本库

> 更新日期：2026-08-03

业务代码应通过 `registry.json` 或明确配置读取字典，不要从 `outputs/`、`raw-out/` 或归档目录寻找“最新文件”。

## 当前别名

| 别名 | 指向 |
|---|---|
| `seed` | `v0_seed` |
| `production` | `v3_frozen` |
| `formal` | `v3_frozen` |
| `v4_base` | `v4_candidate` |
| `candidate` | `v5.3_candidate` |
| `legacy_candidate` | `v4_pro_candidate` |
| `engineering_main` | `main_pipeline_candidate_v1` |

没有 `latest` 别名。当前 JD 开发目标是 `engineering_main`，不是 `candidate`；生产别名尚未切换。

## 工程主字典

`versions/main_pipeline_candidate_v1/` 是复合布局冻结包：

- 岗位：123 个标准岗位；
- 技能：6,676 个标准技能；
- 职责：213 类；
- 场景：49 类。

其 `manifest.json` 与 `engineering_freeze_v1.json` 记录来源、哈希、指标和冻结边界。其他版本保留用于继承链、兼容和复现，不应凭版本号大小自动选用。
