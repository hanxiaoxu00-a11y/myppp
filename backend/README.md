# backend · 后端能力层

[应用服务](application/README.md) 通过 [接口约定](ports.py) 接收可替换的聊天、向量、搜索和记忆能力。[基础设施](infrastructure/README.md) 提供具体实现，[bootstrap.py](bootstrap.py) 负责延迟连接。在线 works.py 只使用快照。[离线管线](pipeline/README.md) 通过[共享标识](domain/README.md) 与在线层约定集合名称。style_store.py 保留既有导入名与向量校验。

这里放被 `scripts/` 和测试复用的后端代码，不直接面向用户。两条链路在这里分开又共用少量工具：

- **相册选片**：`photo_service.py` 管 SQLite 数据，`photo_api.py` 把它暴露成网页接口。
- **风格试聊**：`style_store.py` 封装百炼与 Milvus，`morse.py` 提供本地摩斯码转换。

## 文件说明

| 文件 | 用途 | 被谁使用 |
| --- | --- | --- |
| [`photo_service.py`](photo_service.py) | 相册数据层：建表（photos/files/links/photo_send_history）、路径与文件状态校验、按“保留/收藏”试抽 | `scripts/build_photo_index.py` 建库；`photo_api.py` 读库和试抽；`tests/test_photos.py` |
| [`photo_api.py`](photo_api.py) | FastAPI 接口层：返回选片页面与图片，提供列表、标注、试抽接口；可独立启动 | 浏览器访问；`tests/test_photos.py` |
| [`style_store.py`](style_store.py) | 试聊外部服务接入：读取 `.env` 的 `DASHSCOPE_API_KEY` 调用百炼；封装 Milvus 客户端、集合定义和实体转换 | `scripts/import_style.py`、`import_hua.py`、`import_knowledge.py`、`chat.py`、测试 |
| [`morse.py`](morse.py) | 本地摩斯码：请求识别、汉字转拼音、编码与渲染；不联网 | `scripts/chat.py`；`tests/test_profile_morse.py` |

## 调用关系

```text
scripts/build_photo_index.py ──建库/写索引──> storage/myppp.db
backend/photo_service.py  <──表结构、校验、试抽逻辑──  backend/photo_api.py
                                                              │ HTTP（127.0.0.1:42095）
                                                              ▼
                                              frontend/photo_review.html

scripts/import_style.py ─┐
scripts/import_hua.py   ─┼──> backend/style_store.py ──> 百炼 / Milvus（127.0.0.1:42094）
scripts/import_knowledge.py ─┘          ▲
scripts/chat.py ────────────────────────┘   另用 backend/morse.py
```

## 改这里要知道的

- 服务地址和端口在 config/settings.yaml，模型在 config/models.yaml，.env 只放密钥。
- 相册服务只监听本机，`X-Review: local` 是防浏览器误触的标记，不是认证，不要改成对外监听。
- 四个 Milvus 集合的名字是 `persona_style`（风格）、`dialogue_examples`（匿名互动）、`persona_knowledge`（背景）、`persona_memes`（别名）。
- 改完代码请同步本目录 README 的说明；只查某条链路时可对照 [`scripts/README.md`](../scripts/README.md) 和 [`prompts/README.md`](../prompts/README.md)。

## 作品检索

[离线构建](pipeline/works.py) 将五类资料整理成有来源的摘要，[在线检索](works.py) 读取快照，用作品名、别名、问题类型和向量相似度筛选。新增集合为 persona_music、persona_books、persona_philosophy、persona_profile、fictional_characters。与四个微博相关集合共用 pu_wb。
