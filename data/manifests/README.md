# 数据可用性清单

`raw_sources.json` 只登记仓库能够证明的数据位置、哈希和授权状态，不负责联网下载。
`availability` 为 `pointer_only` 或 `local_not_committed` 的数据不能视为新克隆后可复现；
`license_status` 为 `unverified` 的数据也不能在未完成授权核查前对外再分发。

正式提交前应由数据负责人补齐来源 URL、采集批次、许可依据、行数和内容哈希，随后
在干净环境执行数据校验与全流程复现。开发评测集明确不是盲测集。
