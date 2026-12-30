# tests · 单元测试

test_architecture.py 检查中文说明、目录、依赖方向与循环。test_incremental.py 通过临时清单和模拟集合验证增量处理与模型路由。

用 Python 标准库 `unittest` 编写，位于 `tests/` 但不作为包发布。测试针对**函数和本地接口**，外部服务全部用 mock 或内存数据库替代，不访问真实 Milvus/百炼，也不应修改原始数据。

## 运行

在项目根目录执行：

```powershell
python -B -m unittest discover -s tests -v
```

## 文件说明

| 文件 | 测什么 |
| --- | --- |
| [`test_chat.py`](test_chat.py) | `scripts/chat.py`：回复旁白清理、`/refs` 仅手动查看、模型生成问候、空回复处理、风格与事实分区、四集合检索条数与阈值、别名命中、最近 24 轮上下文；`style_store.embed()` 的向量批次/维度校验 |
| [`test_dataset.py`](test_dataset.py) | `scripts/build_dataset.py`：日存档解析、标题与微博 ID 校验、记忆盒子日期提取、不猜缺失日期、整理内容过滤、精确与近似去重；用 `runpy` 直接加载脚本 |
| [`test_knowledge.py`](test_knowledge.py) | `scripts/build_knowledge.py`：切片拼接可还原且每片不超过 420 字、隐私与版式噪声过滤 |
| [`test_oc.py`](test_oc.py) | 虚构角色检索：七个角色的名单和别名、“铃兰怎么养”等普通说法不误触、旧帖被过滤且不进提示词 |
| [`test_oc_switch.py`](test_oc_switch.py) | 角色切换语句识别、七个虚构角色各自第一人称提示词、角色间上下文隔离、`/new` 重置、不访问 Milvus |
| [`test_tata.py`](test_tata.py) | 塔塔角色切换、提及“塔塔是谁”不切换、切回阿蒲与切回后上下文恢复 |
| [`test_pu_dialogue.py`](test_pu_dialogue.py) | 阿蒲的常驻人设、能力边界、资料来源与多轮消息。模拟模型只验证调用内容和流程，实际语气需另行试聊 |
| [`test_user_profile.py`](test_user_profile.py) | 共享昵称、分角色回喊偏好和历史隔离 |
| [`test_profile_morse.py`](test_profile_morse.py) | 摩斯翻译请求识别、拼音转写、双语会话命令、人物资料卡片匹配与隐私问题拦截 |
| [`test_photos.py`](test_photos.py) | 相册服务：页面/列表/标注、`X-Review` 校验、试抽避开最近发送、路径穿越被拒绝；用内存 SQLite 和 FastAPI `TestClient` |

## 写测试时注意

- 测试会真实读取 `prompts/`、`data/works/oc/`、`data/works/profile/cards.json` 等本地资料，换环境运行前要保证这些文件存在。
- 目前 `test_chat.py`、`test_oc*.py`、`test_tata.py`、`test_profile_morse.py`、`test_pu_dialogue.py` 都会导入 `scripts.chat`，它会在导入时加载角色与卡片数据；修改这些数据可能导致测试失败，这是有意的提示。
- 不要为了测试在真实 `storage/myppp.db` 或 Milvus 上写入；沿用现有的 mock、`patch.object` 与内存 SQLite 做法。
- 新增功能时在对应测试文件补用例；测试文件的模块文档字符串写清覆盖范围。

## 视频字幕回归

在项目根目录运行 `python -B -m unittest discover -s tests -p test_video_persona.py -v`。5 项测试依赖本地 93 份原稿和复审决策，覆盖清单、回拼、分流、复审用途及异常拒绝。未覆盖真实检索效果。
