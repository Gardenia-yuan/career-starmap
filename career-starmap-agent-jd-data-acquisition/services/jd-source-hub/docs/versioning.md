# 去重与版本

identity hash 依次使用来源岗位 ID、规范 URL、公司+标题+地点。content hash 只使用稳定业务原始字段。新 identity 创建版本 1；相同内容只更新 last_seen；内容变化追加版本，永不覆盖历史。版本和 Outbox 由同一 AsyncSession 事务提交。
