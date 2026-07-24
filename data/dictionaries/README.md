# 字典版本库

> 更新日期：2026-07-23

这里是项目唯一的业务字典入口。业务代码通过
`src/common/dictionary_paths.py` 读取 `registry.json`，不应直接引用
`outputs/`、`archive/` 或某位同学交付目录中的字典副本。

## 当前版本

| 版本 | 岗位 | 技能 | 职责 | 场景 | 状态 |
|---|---:|---:|---:|---:|---|
| `v0_seed` | 58 | 67 | 63 | 12 | 初始种子 |
| `v1_bootstrap` | 80 | 121 | 63 | 12 | 历史迭代 |
| `v2_bootstrap` | 88 | 148 | 63 | 13 | 历史迭代 |
| `v3_frozen` | 94 | 182 | 63 | 13 | 当前正式版 |
| `v4_candidate` | 109 | 209 | 63 | 13 | 规则改进候选版 |
| `v4_pro_candidate` | 109 | 228 | 63 | 13 | Pro 自动审核候选版，等待未来300条盲测 |

固定别名：

- `production`、`formal` → `v3_frozen`
- `candidate` → `v4_pro_candidate`
- `seed` → `v0_seed`
- `v4_base` → `v4_candidate`

没有 `latest` 别名，避免候选版被误当成正式版。正式全量任务必须显式使用
`production`；只有完成未来300条盲测、冻结审批和全量重跑后，才能修改
`production` 的指向。

## 文件规则

每个版本目录必须同时包含四类字典和一个 `manifest.json`：

- `position_dict.reviewed.json`
- `skill_dict.reviewed.json`
- `responsibility_dict.reviewed.json`
- `scenario_dict.reviewed.json`
- `manifest.json`

`registry.json` 登记版本状态、父版本、来源运行、审核方式、盲测状态、文件路径、
数量和 SHA-256。解析器每次读取都会检查文件完整性和哈希。

`sample_2022_2026/` 是早期小样本专用参考资产，不属于 V0—V4 主版本谱系。
`outputs/` 中的字典副本是生成和审核证据，应保留，但不作为业务默认入口。
旧登记文件已移入 `../../archive/legacy_metadata/`，不得重新作为业务入口。

重新同步版本快照：

```powershell
.\.venv\Scripts\python.exe scripts\migrate_dictionary_layout.py --execute
```
