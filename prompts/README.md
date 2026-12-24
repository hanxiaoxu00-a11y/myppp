# prompts · 人设与对话提示词资产

这里放**纯文本/JSON 数据**，没有可执行代码。它们决定聊天角色“是谁、怎么说话”，是风格试聊的提示词来源；本目录文件都由 [`scripts/chat.py`](../scripts/chat.py) 读取，相册选片不使用。

## 文件说明

| 文件 | 用途 | 当前是否被代码读取 |
| --- | --- | --- |
| [`persona_v4.md`](persona_v4.md) | 当前“阿蒲”角色设定与边界：第一人称、身份透明、朋友关系等 | 是，默认角色和切回阿蒲时使用 |
| [分析依据](persona_v4_evidence.md) | 样本范围、来源、结论及限制 | 否，仅供人工复核 |
| [旧版 v3](persona_v3.md) | 保留作回退 | 否 |
| [`tata.md`](tata.md) | 塔塔（塔拉撒里昂）人设：虚构世界《星际猎手》的人鱼歌王 | 是，`/tata` 或说出切换语句时使用 |
| [`oc_voices.json`](oc_voices.json) | 七个虚构角色（烬行、度漪、塔塔、斯沃德、铃兰、谶、赛博恩）各自的表达风格、问候语等 | 是：除阿蒲、塔塔外的虚构角色用它拼出“表达建议”，塔塔的问候语用其 `hello` |
| [`relationships.json`](relationships.json) | “shisi”的别名/简称与关系上下文：识别涉及她的话题，以及私人关系提问时的边界提示 | 是：`chat.py` 的 `SHISI`、`PRIVATE_QUESTION`、`conversation_hint` |
| [`persona_v1.md`](persona_v1.md)、[`persona_v2.md`](persona_v2.md) | 阿蒲人设的历史版本，保留供对比 | 否，代码不再读取 |

## 谁还会影响人设

`chat.py` 还会读取两份不在本目录的本地资料，和这里的人设一起组成提示词：

- [`data/works/oc/characters.jsonl`](../data/works/oc/README.md) 与 `excluded_ids.json`：虚构角色的身份与故事切片、旧帖过滤清单；
- [`data/works/profile/cards.json`](../data/works/profile/README.md)：阿蒲的人物资料卡片（按关键词在本地直接回答）。

## 改这里要知道的

- 想调整阿蒲的说话方式改 `persona_v4.md`；想给阿蒲补充事实性资料应改 `data/works/profile/cards.json`，不要把人设文件改成事实库。
- 新增角色或别名只改 JSON 不一定生效：`chat.py` 里还有硬编码的显示名映射（如 `DISPLAY`）与部分判断词，需一起核对。
- 人设里的边界（不编造现实经历、不冒充本人、关系问题留空间）是刻意写的，改提示词时别顺手删掉。
- 改完可用 `python -B -m unittest discover -s tests -v` 检查现有行为是否被破坏。
