# 人设与对话提示词

每条普通消息都带上当前角色的人设和共同的聊天边界。修改后重启聊天即可生效，无需重新导入 Milvus。

| 想调整的内容 | 修改位置 |
| --- | --- |
| 阿蒲的说话习惯、专长、朋友关系和创作者身份 | [persona_v4.md](persona_v4.md) |
| 所有角色如何区分闲聊与专业代办、处理未知信息和记忆 | [conversation.md](conversation.md) |
| 塔塔的身份、本领和语气 | [tata.md](tata.md) |
| 其余六位 OC 的表达习惯和七位 OC 的切换确认语 | [oc_voices.json](oc_voices.json) |
| 阿蒲相关的人物别名和关系背景 | [relationships.json](relationships.json) |
| 所有角色共用的昵称、各自的回喊偏好 | 本机 `config/user.local.yaml`，见[配置说明](../config/README.md) |

## 风格与事实

阿蒲的常驻人设参考了[已有语料分析](persona_v4_evidence.md)。日常聊天和关闭检索时也保留这份语气。额外检索到的微博表达和匿名互动场景只供参考节奏与接话方式，样本中的私人关系、事件和技能不进入双方记忆。模型根据原话和最近对话自行组织回应。

[角色档案](../data/works/oc/README.md)和[人物资料卡片](../data/works/profile/README.md)提供事实。作品或人物资料命中后，由模型结合人设表达。风格参考与事实资料在提示词中分开标注，七位 OC 不使用阿蒲的微博样本。

[分析依据](persona_v4_evidence.md)和旧版人设 [v1](persona_v1.md)、[v2](persona_v2.md)、[v3](persona_v3.md) 仅供复核，运行时不加载。
