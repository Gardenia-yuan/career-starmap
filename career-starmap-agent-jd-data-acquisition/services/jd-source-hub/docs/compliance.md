# 合规边界

只采集公开可访问或用户合法授权的数据，并遵守 robots.txt、站点条款和适用法律。

明确禁止：绕过登录、验证码、付费墙或访问控制；stealth headers、浏览器指纹模拟、代理池、账号池和反检测；提取 Cookie/凭据；采集招聘者联系方式、聊天记录、头像或求职者资料；把 GitHub/论文伪造成 JD。

BOSS 只有在提供授权公开 URL 且 `ENABLE_BOSS_LIVE=true` 时启用。Scrapling 使用可识别身份和保守限速，401/403/登录/验证码/robots 禁止均立即停止。

GitHub Token 和 OpenAlex API key 仅从环境变量读取，不进入事件或数据库；结构化日志会对 `token` 和 `api_key` 字段脱敏。原始对象可能包含来源公开内容，应配置访问控制、加密、保留期限和删除流程。
