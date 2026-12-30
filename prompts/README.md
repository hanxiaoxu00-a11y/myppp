# 人设与对话提示词

每条普通消息都带上当前角色的人设和共同的聊天边界。要切换版本，把新文件放在本目录，修改 [config/settings.yaml](../config/settings.yaml) 下 `personas` 中对应的文件名，重启聊天即可。无需重新导入 Milvus。

| 角色 | 切换命令 | 独立人设 |
| --- | --- | --- |
| 阿蒲 | `/pu` | [persona_v6_2.md](persona_v6_2.md)（保留 [V6.1](persona_v6_1.md)、 [V6](persona_v6.md) 和 [V5](persona_v5.md) 供回退） |
| 烬行 | `/jinxing` | [jinxing.md](jinxing.md) |
| 度漪 | `/duyi` | [duyi.md](duyi.md) |
| 塔塔 | `/tata` | [tata.md](tata.md) |
| 谶 | `/chen` | [chen.md](chen.md) |
| 铃兰 | `/linglan` | [linglan.md](linglan.md) |
| 赛博恩 | `/saiboen` | [saiboen.md](saiboen.md) |
| 斯沃德 | `/siwode` | [siwode.md](siwode.md) |

调整某个角色的说话习惯、思考方式和能力范围，直接改对应的 Markdown。八个角色共用 [conversation.md](conversation.md) 中的交流和记忆边界。个人称呼与回喊偏好见[配置说明](../config/README.md)。

七位 OC 的切换确认语来自 [oc_voices.json](oc_voices.json) 的 `hello`。当前八个角色都已配置独立文件，旧的 `voice` 简介不会叠加到提示词中。

## 风格与事实

日常聊天和关闭检索时也会加载选定的人设。额外检索到的微博表达和匿名互动场景只供参考节奏与接话方式，样本中的私人关系、事件和技能不进入双方记忆。模型根据原话和最近对话自行组织回应。

[角色档案](../data/works/oc/README.md)和[人物资料卡片](../data/works/profile/README.md)提供事实。作品或人物资料命中后，由模型结合人设表达。风格参考与事实资料在提示词中分开标注，七位 OC 不使用阿蒲的微博样本。

历史版本 [v1](persona_v1.md)、[v2](persona_v2.md)、[v3](persona_v3.md)、[v4](persona_v4.md) 和 [v4 分析依据](persona_v4_evidence.md) 保留供对照。程序只加载配置选中的版本。
