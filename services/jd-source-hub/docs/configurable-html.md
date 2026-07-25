# YAML HTML 来源

配置需包含列表 URL、至少一个职位链接选择器、标题和描述选择器。每个字段按顺序使用首个非空节点；相对 URL 通过列表页转为绝对 URL。分页受 max_pages 限制，remove 节点在正文提取前删除。示例见 `configs/sources/example_company.yaml`。
