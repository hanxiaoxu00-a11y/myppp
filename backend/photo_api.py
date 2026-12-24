"""相册选片 HTTP 接口层：把图片库包装成本地 FastAPI 服务。

用途：
- 提供选片页面（GET /）、分组列表（GET /list）、图片文件（GET /image/{uid}）；
- 标记状态（POST /mark/{uid}/{status}）和随机试抽（POST /draw），两者都要求请求头 X-Review: local。

数据来自 backend/photo_service.py 管理的 storage/myppp.db。
入口：先运行 python -B -m scripts.build_photo_index，再运行 python -B -m backend.photo_api，
服务只监听 127.0.0.1:42095。X-Review 只是防浏览器误触发，不是登录认证，不要对外暴露。
"""
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from backend.config import SETTINGS
from backend.photo_service import list_photos, mark_photo, DB, ROOT, available, connect, send_photo

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.get("/")
def home():
    """返回本地选片页面。"""
    return FileResponse(ROOT / "frontend/photo_review.html")


@app.get("/list")
def listing(status: str = "pending", offset: int = 0):
    """查询指定状态下的图片、关联微博和计数。"""
    with connect() as db:
        return list_photos(db, status, offset)


@app.get("/image/{uid}")
def image(uid: str):
    """校验文件仍然有效后返回图片。"""
    with connect() as db:
        path = available(db, uid)
    if not path:
        raise HTTPException(404)
    return FileResponse(path, headers={"X-Content-Type-Options":"nosniff"})


@app.post("/mark/{uid}/{status}")
def mark(uid: str, status: str, x_review: str = Header()):
    """校验本地请求头和状态，更新选片结果。"""
    if x_review != "local" or status not in {"pending", "keep", "favorite", "exclude"}:
        raise HTTPException(400)
    with connect() as db:
        if not mark_photo(db, uid, status):
            raise HTTPException(404)
    return True


@app.post("/draw")
def draw(x_review: str = Header()):
    """验证本地请求并记录一次预览抽取。"""
    if x_review != "local":
        raise HTTPException(400)
    return send_photo(scope="preview")


if __name__ == "__main__":
    import uvicorn
    if not DB.is_file():
        raise SystemExit("请先运行 python -B -m scripts.build_photo_index")
    uvicorn.run(app, host="127.0.0.1", port=SETTINGS["photo_port"], access_log=False)
