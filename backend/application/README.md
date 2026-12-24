# 应用服务

chat.turn 接收会话、角色、文本及注入的检索和回复函数。characters 负责角色命令与本地资料，intent 判断问候、关系和查询，retrieval 筛选证据，prompts 组装人设。新增入口复用 turn，避免在此处读取密钥或创建数据库连接。
