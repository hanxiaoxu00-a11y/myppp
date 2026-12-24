# scripts · 可执行入口与数据流水线

入口操作顺序见下表。公共解析与同步代码已迁入 [pipeline](../backend/pipeline/README.md)。python -B -m scripts.import_works 离线导出作品快照，--check 只核对数据库，--embed 允许补齐向量。python -B -m scripts.check_works --live 会调用外部服务。

项目里“能直接运行”的代码都放在这里，按 `python -B -m scripts.<名字>` 从项目根目录启动。它们是**薄入口 + 编排**：真正的存储、接口、模型调用在 [`backend/`](../backend/README.md)，生成的数据写到 [`datasets/`](../datasets/README.md) 或 [`storage/`](../storage/README.md)。

## 两条主链路

```text
【相册选片】
data/weibo_data/{蒲熠星,啊噗的记忆盒子} 的日存档 + 图片
  -> scripts/build_photo_index.py -> storage/myppp.db
  -> backend/photo_api.py（独立启动）-> frontend/photo_review.html

【风格试聊】
data/weibo_data/... 的日存档
  -> scripts/build_dataset.py -> datasets/weibo-<hash>/core.jsonl 等
  -> scripts/import_style.py -> Milvus pu_wb.persona_style

datasets/hua_profile/samples.jsonl + import_hua.py 里的匿名场景
  -> scripts/import_hua.py -> Milvus pu_wb.dialogue_examples

data/weibo_data/... 的日存档
  -> scripts/build_knowledge.py -> datasets/knowledge-<hash>/chunks.jsonl 等
  -> scripts/import_knowledge.py -> Milvus pu_wb.persona_knowledge、persona_memes

以上四个 Milvus 集合 -> scripts/chat.py -> 百炼 qwen-plus
```

## 文件说明

| 文件 | 用途 | 读什么 | 写什么 / 发什么 | 运行方式 |
| --- | --- | --- | --- | --- |
| [`build_photo_index.py`](build_photo_index.py) | 扫描存档与图片，按内容去重建选片索引 | 两个微博账号的日存档、图片 | 写 `storage/myppp.db` 的 files/links，保留已有 photos 状态 | `python -B -m scripts.build_photo_index` |
| [`build_dataset.py`](build_dataset.py) | 解析存档、按规则分类，构建风格候选集 | 两个微博账号的日存档 | 写 `datasets/weibo-<hash>/`（五组 JSONL + 两份报告） | `python -B -m scripts.build_dataset` |
| [`import_style.py`](import_style.py) | 把核心风格语料向量化写入 `persona_style` | 配置指定的快照 `datasets/weibo-ca3e8e52fb49/core.jsonl` | 调百炼 Embedding，写 Milvus；回读主键和正文 | `python -B -m scripts.import_style` |
| [`import_hua.py`](import_hua.py) | 把人工改写的 16 条匿名互动场景写入 `dialogue_examples` | `datasets/hua_profile/samples.jsonl` + 本文件 `SCENES` | 只对缺失场景调百炼 Embedding，写 Milvus；回读并自检索 | `python -B -m scripts.import_hua` |
| [`build_knowledge.py`](build_knowledge.py) | 逐帖审核、切成不超过 420 字的片段 | 两个微博账号的日存档 | 写 `datasets/knowledge-<hash>/` 的 audit/chunks/stats | `python -B -m scripts.build_knowledge` |
| [`import_knowledge.py`](import_knowledge.py) | 按正文复用切片后核对快照，再按主键增量写入知识集合与别名集合 | 原始存档（经 build_knowledge）、`persona_style` 已有向量 | 写 Milvus；只有加 `--embed` 才对缺失正文调百炼 | `python -B -m scripts.import_knowledge [--embed]` |
| [`chat.py`](chat.py) | 命令行 RAG 试聊：人设 + 检索 + 通义千问 | `prompts/`、`data/works/oc/`、`data/works/profile/cards.json`、Milvus、`.env` | 调百炼对话/Embedding；聊天记录只在内存 | `python -B -m scripts.chat [--ask 消息...] [--no-rag]` |
| [`clean_hua.py`](clean_hua.py) | “花前一栗”存档的历史一次性清洗，默认只预览 | `data/weibo_data/花前一栗/`、[`hua_review.json`](hua_review.json) | 加 `--apply` 才写审计/备份、改源 Markdown、移图片到回收站 | `python -B scripts/clean_hua.py [--apply]` |
| [`hua_review.json`](hua_review.json) | 清洗审核清单：逐条动作、样本句子范围、源档案摘要 `stamp` | — | 只被 `clean_hua.py` 读取 | 不要手改 |

## `chat.py` 内部怎么读

这是最大的文件，可以按“一次用户输入走哪几步”来理解：

1. **命令与角色**　`main()` 读命令行参数，`/oc` 用 `oc_menu()` 展示七人名单。`switch_request()` 解析七个快捷命令、姓名、身份、称呼和 `/pu`。`morse.mode_request/translation_request` 处理摩斯码玩法。
2. **本地回复**　首次问候和部分隐私提问走本地。一般人物问题用关键词缩小检索范围。
3. **检索**　lookup_query() 默认让阿蒲直接聊天。明确问 OC 资料优先用本地档案。其他资料问题共用一次向量化，先查作品，未命中再查四个微博相关集合。
4. **组装与生成**：`build_prompt()` 拼人设、参考文本和当前历史；`reply()` 调 `dashscope("chat/completions", ...)`，再用 `dialogue_only()` 清掉模型带的动作旁白；历史只保留最近 24 轮。
5. **查看来源**：`/refs` 只打印最近的卡片和检索命中，不触发新检索。

## 运行前提与注意

- 单元测试只覆盖到函数级，不替代真实联调：`python -B -m unittest discover -s tests -v`。
- 外部调用包括 import_style.py、import_hua.py、import_knowledge.py --embed、import_works.py --embed、check_works.py --live 及 chat.py 的向量和聊天请求。
- 需要 Milvus 的：四个 `import_*.py` 和 `chat.py`（其容器由 [`infra/`](../infra/README.md) 启动）。
- 按实际启用的供应商在 .env 设置密钥。现有向量库使用百炼。
- **危险操作**：`clean_hua.py --apply` 会改源存档且不可重复；`build_dataset.py` / `build_knowledge.py` 遇到同版本内容被改动会拒绝覆盖，不要手改生成目录。
- 风格快照目录由 config/settings.yaml 的 style_snapshot 指定。

## 作品检索

- [import_works.py](import_works.py) 生成本地快照，带 --check 时核验库内记录，带 --embed 时调用百炼补齐缺失向量。
- [check_works.py](check_works.py) 用 --live 执行检索回归，需要百炼向量接口。它检查选中的主题和部分关键片段，并核对提示词，不评价模型生成的答案。
