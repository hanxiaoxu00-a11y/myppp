# scripts · 可执行入口与数据流水线

入口操作顺序见下表。公共解析与同步代码已迁入 [pipeline](../backend/pipeline/README.md)。python -B -m scripts.import_works 离线导出作品快照，--check 只核对数据库，--embed 允许补齐向量。python -B -m scripts.check_works --live 会调用外部服务。

项目里“能直接运行”的代码都放在这里，按 `python -B -m scripts.<名字>` 从项目根目录启动。它们是**薄入口 + 编排**：真正的存储、接口、模型调用在 [`backend/`](../backend/README.md)，生成的数据写到 [`datasets/`](../datasets/README.md) 或 [`storage/`](../storage/README.md)。

## 两条主链路

```text
【相册选片】
data/weibo_data/{蒲熠星,啊噗的记忆盒子} 的日存档 + 图片
  -> scripts/build_photo_index.py -> storage/myppp.db
  -> backend/photo_api.py（独立启动）-> frontend/photo_review.html

【人格模拟】
微博日存档 + 小红书笔记 + persona_decisions.json
  -> scripts/build_persona.py -> datasets/persona-<hash>/
  -> 核对 config/settings.yaml 中的 persona_snapshot
  -> scripts/import_knowledge.py --check 核对六个集合
  -> persona_style、persona_knowledge、persona_memes 用于日常对话
  -> social_fiction 仅针对《星际猎手》剧情，区分常规资料和 IF
  -> social_promotion、social_unverified 不参与日常检索

datasets/hua_profile/samples.jsonl + import_hua.py 里的匿名场景
  -> scripts/import_hua.py -> Milvus pu_wb.dialogue_examples
```

默认校验不调用向量服务。`--embed` 允许付费补录缺项，遇到版本或内容冲突时停止，不自动迁移或覆盖。旧的 build_knowledge 和 build_xhs 仅供历史版本使用。

## 文件说明

| 文件 | 用途 | 读什么 | 写什么 / 发什么 | 运行方式 |
| --- | --- | --- | --- | --- |
| [`build_photo_index.py`](build_photo_index.py) | 扫描存档与图片，按内容去重建选片索引 | 两个微博账号的日存档、图片 | 写 `storage/myppp.db` 的 files/links，保留已有 photos 状态 | `python -B -m scripts.build_photo_index` |
| [build_persona.py](build_persona.py) | 重放正文审核 | 微博与小红书笔记 | 写入 persona 快照 | `python -B -m scripts.build_persona` |
| [build_video_persona.py](build_video_persona.py) | 重放视频复审与切片 | 93 份字幕及 video_persona_decisions.json | 仅生成 video-persona 快照 | `python -B -m scripts.build_video_persona` |
| [`build_dataset.py`](build_dataset.py) | 解析存档、按规则分类，构建风格候选集 | 两个微博账号的日存档 | 写 `datasets/weibo-<hash>/`（五组 JSONL + 两份报告） | `python -B -m scripts.build_dataset` |
| `import_style.py` | 只核对或补录风格子集 | persona_snapshot | 默认只读 | `python -B -m scripts.import_style [--check 或 --embed]` |
| [`import_hua.py`](import_hua.py) | 把人工改写的 16 条匿名互动场景写入 `dialogue_examples` | `datasets/hua_profile/samples.jsonl` + 本文件 `SCENES` | 只对缺失场景调百炼 Embedding，写 Milvus；回读并自检索 | `python -B -m scripts.import_hua` |
| [`build_knowledge.py`](build_knowledge.py) | 逐帖审核、切成不超过 420 字的片段 | 两个微博账号的日存档 | 写 `datasets/knowledge-<hash>/` 的 audit/chunks/stats | `python -B -m scripts.build_knowledge` |
| `import_knowledge.py` | 核对六个社交资料集合 | persona_snapshot | 仅 --embed 允许补录 | `python -B -m scripts.import_knowledge [--check 或 --embed]` |
| [`chat.py`](chat.py) | 命令行 RAG 试聊：人设 + 检索 + 通义千问 | `prompts/`、`data/works/oc/`、`data/works/profile/cards.json`、Milvus、`.env` | 调百炼对话/Embedding；聊天记录只在内存 | `python -B -m scripts.chat [--ask 消息...] [--no-rag]` |
| [`clean_hua.py`](clean_hua.py) | “花前一栗”存档的历史一次性清洗，默认只预览 | `data/weibo_data/花前一栗/`、[`hua_review.json`](hua_review.json) | 加 `--apply` 才写审计/备份、改源 Markdown、移图片到回收站 | `python -B scripts/clean_hua.py [--apply]` |
| [`hua_review.json`](hua_review.json) | 清洗审核清单：逐条动作、样本句子范围、源档案摘要 `stamp` | — | 只被 `clean_hua.py` 读取 | 不要手改 |

## `chat.py` 内部怎么读

一条消息从命令行到模型会经过以下步骤。

1. **命令与角色**　`main()` 读命令行参数，`/oc` 用 `oc_menu()` 展示七人名单。`switch_request()` 解析七个快捷命令、姓名、身份、称呼和 `/pu`。`morse.mode_request/translation_request` 处理摩斯码玩法。
2. **会话**　`chat.turn()` 取出当前角色的历史。阿蒲的单独点名和约定的连喊在本地回应，普通问候和带称呼的话交给模型。
3. **检索**　`lookup_query()` 判断是否需要资料。OC 档案优先在本地读取。其他资料问题共用一次向量化，先查作品等资料，未命中再查四个微博相关集合。
4. **组装与生成**　`build_prompt()` 组合人设和称呼，分开标记风格参考与事实。`reply()` 把这些内容、当前角色的历史和本轮消息交给配置的模型，清理格式后保留最近 24 轮。
5. **查看来源**：`/refs` 只打印最近的卡片和检索命中，不触发新检索。

## 运行前提与注意

- 单元测试只覆盖到函数级，不替代真实联调：`python -B -m unittest discover -s tests -v`。
- 外部调用包括 import_style.py --embed、import_hua.py、import_knowledge.py --embed、import_works.py --embed、check_works.py --live 及 chat.py 的向量和聊天请求。
- 需要 Milvus 的：四个 `import_*.py` 和 `chat.py`（其容器由 [`infra/`](../infra/README.md) 启动）。
- 按实际启用的供应商在 .env 设置密钥。现有向量库使用百炼。
- **危险操作**：`clean_hua.py --apply` 会改源存档且不可重复；`build_dataset.py` / `build_knowledge.py` 遇到同版本内容被改动会拒绝覆盖，不要手改生成目录。
- 正文导入读取 config/settings.yaml 的 persona_snapshot。视频复审快照独立核验，已批准的记录纳入同一严格同步清单。

## 作品检索

- [import_works.py](import_works.py) 生成本地快照，带 --check 时核验库内记录，带 --embed 时调用百炼补齐缺失向量。
- [check_works.py](check_works.py) 用 --live 执行检索回归，需要百炼向量接口。它检查选中的主题和部分关键片段，并核对提示词，不评价模型生成的答案。
