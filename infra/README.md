# infra · 本地 Milvus 运行环境

风格试聊需要本地 Milvus 保存四类向量，这里放启动容器用的脚本和嵌入 etcd 的配置；相册选片不使用本目录。

## 文件说明

| 文件 | 用途 |
| --- | --- |
| [`start-milvus.ps1`](start-milvus.ps1) | 首次创建并启动 Milvus 单机容器 `myppp-milvus`：使用本机已有镜像 `milvusdb/milvus:v2.6.9`（`--pull never`），把 `127.0.0.1:42094` 映射到容器 `19530`，数据保存在 Docker 卷 `myppp-milvus-data`，并挂载只读的 `embedEtcd.yaml` |
| [`embedEtcd.yaml`](embedEtcd.yaml) | Milvus 内嵌 etcd 的配置：监听地址、存储配额、自动压缩策略 |

## 在整体架构里的位置

[`backend/style_store.py`](../backend/style_store.py) 里的 `URI = "http://127.0.0.1:42094"` 指向这里的容器；`scripts/import_style.py`、`import_hua.py`、`import_knowledge.py` 向它写入数据，`scripts/chat.py` 从它检索。

## 使用与注意

- 已有容器时只需 `docker start myppp-milvus`；全新环境运行 `./infra/start-milvus.ps1`（需 Docker Desktop 和上述镜像）。
- 脚本**不负责建库**，首次创建后需用 pymilvus 在容器里建 `pu_wb` 数据库，具体命令见根目录 [`README.md`](../README.md)。
- 停服务用 `docker stop myppp-milvus`；聊天进程退出不会停 Milvus。端口 `42094`、容器名和数据卷不要与其他项目冲突。
- 改动端口或容器名时，要同步 `backend/style_store.py` 和根目录文档。
