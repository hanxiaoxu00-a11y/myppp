# myppp · 星际来信

## 分层与运行路径

项目以一个 Python 应用部署。入口负责组装依赖，聊天用例通过函数和协议使用外部能力。参阅 [后端导航](backend/README.md)、[配置教程](config/README.md)、[测试说明](tests/README.md) 和 [重构验证记录](REFACTOR.md)。

```mermaid
flowchart LR
    CLI[命令行] --> Chat[聊天用例]
    Chat --> Intent[角色与意图]
    Chat --> Memory[角色会话]
    Chat --> Evidence[检索与证据选择]
    Evidence --> Index[本地作品题名快照]
    Evidence --> DB[(Milvus)]
    Chat --> Prompt[人设与上下文]
    Prompt --> Factory[YAML 模型工厂]
    Factory --> Provider[兼容聊天接口]
    Page[选片页面] --> API[FastAPI] --> Photo[相册服务] --> SQLite[(SQLite)]
```

## 离线数据流

```mermaid
flowchart LR
    Source[存档与审核资料] --> Parse[解析和分类]
    Parse --> Cache{指纹命中}
    Cache -->|是| Snapshot[复用本地切片]
    Cache -->|否| Split[生成变化部分] --> Snapshot
    Snapshot --> Verify[主键与内容核验]
    Verify -->|缺失| Embed[复用或按授权向量化] --> DB[(Milvus)]
    Verify -->|已有内容冲突| Stop[保留现状并提示差异]
```

在线启动和聊天不创建切片。题名检索需要 datasets/works_v1 快照。缺失时先执行 `python -B -m scripts.import_works`。修改资料后手动运行相关离线命令，重新启动聊天加载快照。首次建立作品清单需要本地扫描，微博可复用旧 chunks.jsonl。后续仍需读源文件、审核和全局去重。storage/manifests 保存本地切片缓存，不含对话。相同主键正文改变或严格集合存在多余记录时停止导入，需单独核对后再迁移，禁止直接清库。

`.gitignore` 默认忽略 data 下的媒体与未知文件，允许 Markdown、作品 JSON/JSONL 和 XHS_data 占位文件。已追踪文件不受忽略规则影响。


一个在本机运行的个人实验项目，包含两条相互独立的链路：

- **相册选片**：扫描微博存档中的图片，按内容去重，在浏览器里筛选、收藏，并从保留/收藏的照片中随机试抽。
- **风格试聊**：清洗微博存档文字，向量化写入 Milvus，检索相似片段后调用通义千问进行带人设提示词的命令行试聊。

项目面向本地自用，不是生产服务，也没有账号体系，与相关平台、账号或官方无关联。请遵守平台规则、版权和隐私要求。

## 功能概览

| 模块 | 你能做什么 | 入口 |
| --- | --- | --- |
| 相册选片 | 按待筛/保留/收藏/排除浏览图片；键盘快捷标注；查看图片关联的微博；随机试抽 | `frontend/photo_review.html` + FastAPI |
| 风格试聊 | 基于检索增强的 CLI 聊天；查看检索来源；开关 RAG；重置上下文 | `scripts/chat.py` |
| 语料处理 | 把年度存档 Markdown 解析、过滤、去重、分类为多组 JSONL | `scripts/build_dataset.py` |
| 向量导入 | 将核心候选向量化并写入本地 Milvus，回读校验 | `scripts/import_style.py` |
| 一次性清洗 | 按审核清单清理“花前一栗”存档，默认只预览 | `scripts/clean_hua.py` |

数据流：

```text
相册选片
微博 Markdown + 图片
  -> scripts.build_photo_index
  -> storage/myppp.db (SQLite)
  -> backend.photo_api (127.0.0.1:42095)
  -> 浏览器中的 frontend/photo_review.html

风格试聊
微博 Markdown
  -> scripts.build_dataset
  -> datasets/weibo-<hash>/core.jsonl 等
  -> scripts.import_style + text-embedding-v4
  -> Milvus pu_wb.persona_style
花前一栗审核样本 -> scripts.import_hua（只向量化匿名场景）
  -> Milvus pu_wb.dialogue_examples
scripts.build_knowledge -> scripts.import_knowledge -> persona_knowledge + persona_memes
人设 + 当前角色历史 + 按需检索的资料 -> scripts.chat -> 角色对应的聊天模型
```

## 文档导航

每个目录都有一份 README 说明职责、文件分工和上下游关系；每个 `.py` 文件开头的模块文档字符串说明该文件用途。

| 想弄明白 | 请看 |
| --- | --- |
| 有哪些能直接运行的入口、数据和导入的先后顺序 | [`scripts/README.md`](scripts/README.md) |
| 相册数据层、HTTP 接口、百炼/Milvus 接入、摩斯码转换 | [`backend/README.md`](backend/README.md) |
| 选片页面如何调用接口 | [`frontend/README.md`](frontend/README.md) |
| 聊天角色的人设与提示词资源 | [`prompts/README.md`](prompts/README.md) |
| Milvus 容器如何启动 | [`infra/README.md`](infra/README.md) |
| SQLite 里存了什么 | [`storage/README.md`](storage/README.md) |
| 原始数据与整理资料分别放在哪 | [`data/README.md`](data/README.md) |
| 生成快照的含义与版本规则 | [`datasets/README.md`](datasets/README.md) |
| 测试覆盖什么、怎么跑 | [`tests/README.md`](tests/README.md) |

建议的阅读顺序：先看本页的功能概览和数据流，再看 `scripts/` 的流程图与文件表，需要细节时跳到具体脚本对应的 `backend/`、`prompts/` 或数据目录 README。

## 目录结构

| 路径 | 作用 |
| --- | --- |
| [`backend/photo_service.py`](backend/photo_service.py) | 图片库 SQLite 模型、路径校验、可用性检查、试抽逻辑 |
| [`backend/photo_api.py`](backend/photo_api.py) | 选片 FastAPI 服务，监听 `127.0.0.1:42095` |
| [`backend/style_store.py`](backend/style_store.py) | 百炼 HTTP 调用、Embedding 校验、Milvus 集合定义与实体转换 |
| [`frontend/photo_review.html`](frontend/photo_review.html) | 单文件选片页面，内联 CSS/JS，无前端构建步骤 |
| [`scripts/build_dataset.py`](scripts/build_dataset.py) | 离线构建风格候选集，生成分类 JSONL 和质量/风格报告 |
| [`scripts/import_style.py`](scripts/import_style.py) | 导入核心语料至 Milvus |
| [`scripts/chat.py`](scripts/chat.py) | 命令行 RAG 试聊 |
| [`scripts/build_photo_index.py`](scripts/build_photo_index.py) | 扫描存档，建立图片/微博关联索引，重建选片数据库 |
| [`scripts/clean_hua.py`](scripts/clean_hua.py)、[`scripts/hua_review.json`](scripts/hua_review.json) | “花前一栗”存档的一次性清理与审核清单，**不要随意 `--apply`** |
| [`prompts/persona_v5.md`](prompts/persona_v5.md) | 阿蒲默认人设，版本由 [settings.yaml](config/settings.yaml) 的 `personas` 指定 |
| [`infra/start-milvus.ps1`](infra/start-milvus.ps1)、[`infra/embedEtcd.yaml`](infra/embedEtcd.yaml) | 全新环境启动 Milvus 容器及嵌入式 etcd 配置 |
| [`tests/`](tests/) | 单元测试，使用内存 SQLite 和 mock，不依赖真实外部服务 |
| `data/weibo_data/` | 原始微博存档和图片；代码主要读取 `蒲熠星`、`啊噗的记忆盒子` 两个目录 |
| `data/XHS_data/`、`data/weibo_data/report/` | 当前代码未直接引用，属于已有数据资产 |
| `datasets/weibo-<hash>/` | 生成的分组 JSONL 与报告；当前快照为 `datasets/weibo-ca3e8e52fb49/` |
| `datasets/hua_profile/` | 一次性清洗的审计记录、样本与备份 |
| `storage/myppp.db` | 相册选片数据库 |
| [`.env.example`](.env.example) | 环境变量示例；**当前缺少试聊实际需要的 `DASHSCOPE_API_KEY`** |

## 环境与准备

- Python **3.10+**（代码使用了 `zip(..., strict=True)` 等特性）。
- Windows 环境用于当前开发；Milvus 启动脚本为 PowerShell，`clean_hua.py --apply` 也仅支持 Windows。
- Docker Desktop（仅风格试聊需要 Milvus）。
- 阿里云百炼 API Key（仅风格试聊需要）。

项目当前没有 `requirements.txt` 或 `pyproject.toml`。按代码中的导入，安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install fastapi uvicorn pymilvus python-dotenv httpx PyYAML
```

- `fastapi` 会带入 `starlette`；`uvicorn` 用于启动选片服务。
- `httpx` 仅 `fastapi.testclient`/单元测试需要。
- SQLite 使用 Python 标准库 `sqlite3`，无需额外安装。

### `.env` 配置

在项目根目录创建 `.env`。**当前只有试聊链路读取环境文件，且只读取 `DASHSCOPE_API_KEY`**：

```dotenv
DASHSCOPE_API_KEY=你的百炼_API_Key
```

注意：

- [`.env.example`](.env.example) 里目前没有 `DASHSCOPE_API_KEY`，需要手动补上；其余 `DEEPSEEK_API_KEY`、`DOUBAO_*`、`MILVUS_URI`、`NEO4J_*` 等键在现有代码中未被引用。
- Milvus 地址、数据库名、集合名、模型名、端口都写在代码常量里，不使用 `.env` 中的 `MILVUS_URI`、`MILVUS_DB_NAME`。
- 百炼默认使用北京兼容接口 `https://dashscope.aliyuncs.com/compatible-mode/v1/`。
- `.env` 含密钥，**不要提交或外传**。

## 一、相册选片

### 快速开始

在项目根目录运行：

```powershell
# 已有 storage/myppp.db 时可跳过；更换/新增图片后重新运行以刷新索引
python -B -m scripts.build_photo_index

# 启动本地选片服务
python -B -m backend.photo_api
```

打开 <http://127.0.0.1:42095/>。

已有数据库时也可以直接启动服务；全新环境必须先建索引，否则服务会提示“请先运行 python -B -m scripts.build_photo_index”。

### 页面操作

- 顶部分组：**待筛 / 保留 / 收藏 / 排除 / 全部**，显示各自数量。
- 左侧显示当前图片，右侧显示这张图关联的全部微博位置、序号和正文。
- 底部按钮：上一张、排除、保留、收藏、跳过、撤销。
- 键盘快捷键：`←` 排除、`→` 保留、`↓` 跳过、`空格` 收藏。
- “随机试抽”只从**保留**和**收藏**中抽取，且要求对应图片文件仍存在、大小和修改时间与索引一致。
- **排除只会改变状态，不删除原图**；试抽预览也不改变状态。
- “撤销”只能撤销当前页面会话中最近一次标注，刷新页面后不可用。

### 索引规则

- 扫描 [`data/weibo_data/蒲熠星`](data/weibo_data/蒲熠星) 与 [`data/weibo_data/啊噗的记忆盒子`](data/weibo_data/啊噗的记忆盒子) 下的 `YYYY-MM/YYYY-MM-DD.md` 及图片。
- 只索引 `.jpg` / `.jpeg` / `.gif` / `.png` / `.webp`，并要求解析后的路径仍在允许的数据目录内。
- 微博 ID 来自存档中的 `<!-- weibo_id: ... -->`，图片来自正文中的 Markdown 图片引用。
- 同一内容的多张副本共享一个图片 ID（文件内容的 SHA-256），但各自的 `files`/`links` 记录会保留，因此同一张图可以对应多条微博。
- `photos` 表保存人工状态；重建索引只替换 `files`/`links`，按内容 ID 保留已有照片状态。
- 文件大小或修改时间变化会重新计算哈希；图片内容变化后视为新图，状态回到待筛。
- 已删除的图片不会出现在列表或试抽中。
- 扫描结果为空或 Markdown 存档格式异常时会报错退出，不会静默生成空库。

### 接口一览

服务只提供本地接口，FastAPI 文档路由（`/docs`、`/redoc`、`/openapi.json`）已关闭；`TrustedHostMiddleware` 只允许 `localhost` 和 `127.0.0.1` 主机名。

| 方法与路径 | 说明 |
| --- | --- |
| `GET /` | 返回选片页面 `frontend/photo_review.html` |
| `GET /list?status=pending&offset=0` | 返回分组统计 `stats`、当前条目 `item`（含关联帖子）和校正后的 `offset`。`status` 可用 `pending`、`keep`、`favorite`、`exclude`、`all` |
| `GET /image/{uid}` | 返回图片文件；路径非法、文件缺失或大小/修改时间与索引不一致时返回 404 |
| `POST /mark/{uid}/{status}` | 将照片标记为 `pending`、`keep`、`favorite`、`exclude`；必须带请求头 `X-Review: local` |
| `POST /draw` | 从保留/收藏中抽一张，返回 ID 数组；必须带 `X-Review: local` |

说明：

- `/mark` 缺少必填请求头 `X-Review` 时由 FastAPI 返回 422；请求头的值不是 `local` 或状态非法时返回 400；照片不存在返回 404。`/draw` 缺少该请求头同样返回 422。
- `/draw` 返回空数组表示暂无可用照片。
- `photo_service.send_photo(count=1, scope="chat")` 支持 1 到 9 张，但当前 HTTP 接口固定抽取 1 张，作用域为 `preview`。
- 试抽会优先选最久未被该作用域抽中的图片，同一优先级内随机；每个作用域只回看最近 20 次发送记录，并写入 `photo_send_history`。
- 选片库没有身份认证。`X-Review: local` 只是防止浏览器误触发写操作的本地标记，不能当作安全凭证；请勿将服务暴露到公网或改成非回环地址监听。

## 二、风格试聊

### 1. 构建候选语料（可选）

```powershell
python -B -m scripts.build_dataset
```

- 脚本使用 PyYAML 加载配置，读取 `data/weibo_data/蒲熠星` 和 `data/weibo_data/啊噗的记忆盒子` 的日存档。
- 它会跳过编辑历史快照，严格校验标题、日期和微博 ID 数量；解析失败会报错，不静默丢弃记录。
- 输出目录按全部输出文件的内容哈希命名，例如 `datasets/weibo-ca3e8e52fb49/`，其中包含：
  - `core.jsonl`：短句、含口语/互动标记的核心候选
  - `extended.jsonl`：较长或宣传类等扩展候选
  - `duplicates.jsonl`：忽略空白后正文重复的记录
  - `review.jsonl`：转发、提及、日期存疑、同日近似重复等待人工核对的记录
  - `excluded.jsonl`：整理说明、空正文、无独立文字等排除记录
  - `quality_report.md`、`style_report.md`：质量与表达特征统计
- 如果同版本输出目录已存在但内容被改过，脚本会报错并保留现场，不覆盖已有数据。

> 风格导入默认读取 datasets/weibo-ca3e8e52fb49/core.jsonl。切换快照时修改 config/settings.yaml 中的 style_snapshot。

### 2. 启动 Milvus

已有容器时（Docker Desktop 先启动）：

```powershell
docker start myppp-milvus
```

全新环境首次创建容器：

```powershell
# 需要本机已有镜像 milvusdb/milvus:v2.6.9；脚本使用 --pull never，不会自动拉取
./infra/start-milvus.ps1
```

启动脚本会创建名为 `myppp-milvus` 的独立容器，把 `127.0.0.1:42094` 映射到容器内的 `19530`，数据持久化到 Docker 卷 `myppp-milvus-data`。首次创建后还需用 pymilvus 创建数据库 `pu_wb`（脚本不负责建库）：

```powershell
python -c "from pymilvus import MilvusClient; c=MilvusClient(uri='http://127.0.0.1:42094'); c.create_database('pu_wb'); c.close()"
```

维护命令：`docker stop myppp-milvus` 停止服务；端口 `42094` 和数据卷不要与其他容器冲突。关闭试聊进程不会停止 Milvus。

### 3. 导入核心语料

```powershell
python -B -m scripts.import_style
```

- 读取配置指定的 `core.jsonl`，校验主键唯一、`category == "core"` 且正文非空。
- 调用百炼 `text-embedding-v4`，每批 10 条，维度 1024。
- 写入 `pu_wb.persona_style` 集合；`id` 为主键，向量索引为 `FLAT` + `COSINE`。
- 集合以描述字段 `myppp-v1/text-embedding-v4` 标记结构；如果同名集合已存在但标记不同，脚本会报错且不改动原集合。
- 仅插入缺失主键，导入后会回读全部主键与正文进行校验；**不会删除本次清单之外的旧记录**。
- 清理并重建集合应手动在 Milvus 中处理；缺失且不可复用的向量会产生 API 费用。

### 4. 开始试聊

```powershell
python -B -m scripts.chat
```

也可以一次发送多条消息后退出，或关闭检索：

```powershell
python -B -m scripts.chat --ask "晚上好" "今天有点累"
python -B -m scripts.chat --no-rag
```

| 命令/参数 | 作用 |
| --- | --- |
| `/refs` | 手动查看最近一轮的检索结果，包括作品、角色和风格参考 |
| `/rag` | 开关检索，关闭后仍会调用所选聊天模型 |
| `/new` | 清空当前上下文和检索结果 |
| `/quit` | 退出（`Ctrl+C` / EOF 也可退出） |
| `--ask 消息...` | 依次发送多条消息后退出 |
| `--no-rag` | 启动时关闭检索 |
| `--refs` | 兼容旧命令，不再自动打印来源 |

### 一条消息如何生成

- 单独叫“蒲蒲”时使用约定的自动回复，整句连喊至少两声“蒲蒲”时按配置对称回喊。带称呼说其他事仍由模型接话。切换角色时的确认语和摩斯码转换在本地处理。
- [阿蒲人设](prompts/persona_v5.md)包含说话习惯、兴趣和专长。[共同提示词](prompts/conversation.md)补充聊天和记忆边界。更换人设版本只需修改 [settings.yaml](config/settings.yaml) 中 `personas` 下对应的文件名并重启聊天，详见[配置指南](config/README.md#切换人设版本)。
- 每个角色在当前进程保留最近 24 轮对话。**聊天记录不落盘**。`/new` 或重启会清空历史。所有角色共用的称呼只需在本机 `config/user.local.yaml` 修改 `nickname`，重启生效，见[配置指南](config/README.md)。
- 日常闲聊使用常驻人设，不做向量查询。需要资料时优先使用本地角色档案，其他资料问题先查作品等集合。未命中时可参考微博表达和匿名互动场景，单独标明它们只供学习语气。人物与作品事实另列。
- 风格和互动阈值为 0.50。知识取前 4 条，阈值为 0.60。别名从最多 100 条候选中取首个字面命中，优先于知识，两者共取最多 2 篇，按微博 ID 去重。互动参考仅传匿名改写的场景描述，不传第三方转述原句。
- 新环境首次准备互动集合时运行 `python -B -m scripts.import_hua`。它核对本地样本后只对缺失的匿名场景调用百炼生成向量，可能产生费用。现有环境无需重导。
- 聊天模型由 [config/models.yaml](config/models.yaml) 选择。即使关闭检索，当前角色的人设、已配置的称呼、最近对话和本轮消息也会发给所选模型。问候也可能产生调用费用。

### 关键配置

普通参数由 YAML 控制，密钥按供应商从 `.env` 读取。

| 配置 | 当前值 | 位置 |
| --- | --- | --- |
| Milvus 地址 | `http://127.0.0.1:42094` | `config/settings.yaml` |
| 数据库 / 集合 | `pu_wb` / `persona_style`、`dialogue_examples`、`persona_knowledge`、`persona_memes` | `config/settings.yaml` 和 `backend/domain/catalog.py` |
| 集合结构标记 | `myppp-v1/text-embedding-v4` | `backend/style_store.py` |
| Embedding 模型 | `text-embedding-v4`，1024 维 | `config/models.yaml` |
| 聊天模型 | `qwen-plus` | `config/models.yaml` |
| 检索条数 / 阈值 | 风格 3、互动 1（0.50），背景含别名最多 2（0.60 或别名命中） | `backend/application/retrieval.py` 和 `config/settings.yaml` |
| 发送给模型的历史 | 最近 24 轮消息 | `config/settings.yaml` 的 `history_turns` |
| 图片服务端口 | `127.0.0.1:42095` | `backend/photo_api.py` |

## 一次性清洗脚本（谨慎）

[`scripts/clean_hua.py`](scripts/clean_hua.py) 是针对 `data/weibo_data/花前一栗` 的历史一次性脚本，不属于选片或试聊的常规启动流程：

```powershell
# 只做预览：核对清单、统计变更，不写文件
python -B scripts/clean_hua.py
```

- 审核动作和抽句规则在 [`scripts/hua_review.json`](scripts/hua_review.json)。
- `--apply` 会校验源存档摘要与清单中的 `stamp` 一致，然后：
  - 在 `datasets/hua_profile/` 创建审计输出和原始 Markdown 压缩备份（目录已存在会拒绝覆盖）；
  - 按清单删除/截短源 Markdown，必要时删除整天文件；
  - 将不再被任何保留内容引用的图片移入 Windows 回收站。
- 源存档被改动过或已完成清理时会拒绝重复应用旧清单。
- **不要把 `--apply` 当成可重复执行的数据同步脚本；运行前必须确认备份、审核清单和恢复方式。**

## 测试

```powershell
python -B -m unittest discover -s tests -v
```

| 测试文件 | 覆盖内容 |
| --- | --- |
| [`tests/test_photos.py`](tests/test_photos.py) | 页面/列表/标注、必填 `X-Review` 校验、试抽避开最近发送、路径穿越拒绝 |
| [`tests/test_chat.py`](tests/test_chat.py) | 阈值过滤、最近 24 轮上下文窗口、Embedding 排序与维度/异常校验 |
| [`tests/test_dataset.py`](tests/test_dataset.py) | 存档解析、提取日期与话题、过滤规则、精确重复与近似重复 |

测试使用内存 SQLite 和 mock 的百炼调用，不访问真实 Milvus/百炼服务，也不应修改原始数据。

## 隐私、安全与已知限制

- `.env`、`data/`、`datasets/`、`storage/` 包含密钥、语料或本地数据库，属于敏感数据。若纳入 Git，务必先配置 `.gitignore` 排除它们；当前项目目录也不是 Git 仓库。
- 需要向量检索时，查询文本会发给向量服务。采用的资料和风格参考会随对话发给当前角色的聊天模型。不要输入或导入不允许发给相应服务的内容。
- 选片服务只适合本机使用：仅监听 `127.0.0.1`，主机白名单为 `localhost`/`127.0.0.1`，无登录、无 TLS、无 CORS、无多用户隔离。`X-Review: local` 不是认证机制。
- 当前只有选片 Web 页面；试聊只有 CLI，没有集成到 Web 页面，也没有持久化聊天记录。
- 集合名称由 backend/domain/catalog.py 定义；没有依赖锁文件或数据库迁移脚本。
- 删除原图、重建 Milvus 集合等操作不由日常页面完成；需要手动维护并自行备份。

### 微博全量切片与增量入库

在项目根目录运行 `python -B -m scripts.build_knowledge`，本地生成 datasets/knowledge-* 下的逐帖审核记录、切片和统计。仅扫描本人和记忆盒子。短帖一条一片，长帖优先按句切分，每片最多 420 字。

已有风格集合后运行 `python -B -m scripts.import_knowledge` 会核对缺口，缺失内容均能复用已有向量时会直接补写。追加 `--embed` 才允许付费向量化缺失正文。中断可重跑，避免并发导入。已有主键内容变化或库内有额外记录时停止，需人工核对。聊天启用检索前需准备四个微博集合与五个作品集合。
