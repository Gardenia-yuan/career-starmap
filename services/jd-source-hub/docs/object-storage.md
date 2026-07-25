# 对象存储

LocalObjectStorage 用于开发测试，MinIOObjectStorage 使用 S3 客户端。原始响应先写对象存储，再 transform。Local URI 和 S3 key 均做根目录/路径检查；对象伴随 content-type、size 和 SHA-256 元数据。列表 API 不返回大 payload。
