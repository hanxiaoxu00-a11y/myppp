# storage · 本地持久化数据

这里只放相册选片用的 SQLite 数据库；风格试聊的向量在 Docker 卷 `myppp-milvus-data` 里，不在此目录；聊天记录不落盘。

## 文件说明

| 文件 | 用途 |
| --- | --- |
| [`myppp.db`](myppp.db) | 相册选片数据库，由 [`scripts/build_photo_index.py`](../scripts/build_photo_index.py) 建立和刷新，被 [`backend/photo_api.py`](../backend/photo_api.py) 读写 |

## 库里的四张表（在 `backend/photo_service.py` 的 `init()` 定义）

| 表 | 存什么 | 怎么变 |
| --- | --- | --- |
| `photos` | 每张唯一图片（ID 为内容 SHA-256）及人工状态：`pending` / `keep` / `favorite` / `exclude` | 页面标注时更新；重建索引只新增不删除已有状态 |
| `files` | 每个图片文件副本的路径、所属图片 ID、大小、修改时间 | 重建索引时整体替换 |
| `links` | 每个文件副本关联的微博（路径、帖子 ID、正文、图片在帖中的序号） | 重建索引时整体替换，用于页面右侧显示来源微博 |
| `photo_send_history` | 试抽发送历史（作用域、图片 ID、时间） | 每次 `/draw` 或 `send_photo()` 追加 |

## 改这里要知道的

- 不要手工改库文件；需要刷新索引时重新运行 `python -B -m scripts.build_photo_index`，已有标注状态会按图片内容保留。
- 重建索引按内容 SHA-256 去重：图片内容变了会被当成新图，状态回到 `pending`；文件被删后不再出现在列表和试抽中。
- 试抽只从 `keep`/`favorite` 中选，并参考 `photo_send_history` 最近 20 条记录避开刚发过的图片。
- `myppp.db` 是可再生成的本地数据，但包含个人筛选记录；与 `data/`、`datasets/` 一样属于不应随手提交或外传的内容。
- 删除数据库后页面服务会提示先重建索引；重建前建议先备份现有库以保留标注状态。
