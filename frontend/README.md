# frontend · 相册选片页面

这里只有一个文件，负责“相册选片”的浏览器界面；**风格试聊没有网页界面，只有命令行**。

## 文件说明

| 文件 | 用途 |
| --- | --- |
| [`photo_review.html`](photo_review.html) | 单文件选片页：HTML、内联 CSS 和原生 JavaScript 写在一起，无构建步骤、无第三方前端依赖 |

## 它怎么工作

页面由 [`backend/photo_api.py`](../backend/photo_api.py) 的 `GET /` 直接返回，在浏览器里再调用同一服务的接口：

| 页面动作 | 调用的接口 |
| --- | --- |
| 打开页面、切换分组/翻页 | `GET /list?status=...&offset=...` |
| 显示当前图片、试抽预览 | `GET /image/{uid}` |
| 上一张/下一张、标注保留/收藏/排除/跳过、撤销 | `POST /mark/{uid}/{status}`（带 `X-Review: local` 请求头） |
| 随机试抽 | `POST /draw`（带 `X-Review: local` 请求头，只从保留/收藏中抽） |

可以做的事：按“待筛/保留/收藏/排除/全部”浏览，键盘 `←` 排除、`→` 保留、`↓` 跳过、`空格` 收藏，查看图片关联的全部微博正文。排除只改状态，不删原图；撤销只在当前页面会话内有效。

## 改这里要知道的

- 接口的返回结构以 `backend/photo_api.py` 为准，改页面请求时要和它一起改。
- 启动方式：项目根目录运行 `python -B -m backend.photo_api`，再打开 `http://127.0.0.1:42095/`（需要先有 `storage/myppp.db`）。
- 页面只管选片，不含登录、多用户或公网部署能力；细节见根目录 [`README.md`](../README.md)。
