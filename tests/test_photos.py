"""test_photos：相册选片服务（backend/photo_api.py、photo_service.py）的单元测试。

覆盖：首页与列表、标注后统计变化、X-Review 请求头校验、试抽只取保留/收藏并避开最近发送、
以及越出允许目录的图片路径被拒绝。使用内存 SQLite 与 FastAPI TestClient，不读写真实数据库。
"""
import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend import photo_api, photo_service as svc


class TestPhotos(unittest.TestCase):
    """相册服务。"""
    def setUp(self):
        """建立内存相册并注入测试客户端。"""
        db = sqlite3.connect(":memory:", check_same_thread=False)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        svc.init(db)
        for uid in "abc":
            db.execute("INSERT INTO photos(id) VALUES (?)", (uid,))
            db.execute("INSERT INTO files VALUES(?,?,0,0)", (uid, uid))
        db.commit()

        @contextmanager
        def connect(*args):
            """为接口和服务共用内存数据库连接。"""
            with db:
                yield db

        for module in (photo_api, svc):
            p = patch.object(module, "connect", connect)
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(photo_api.app, base_url="http://127.0.0.1")
        self.addCleanup(self.client.close)
        self.headers = {"X-Review":"local"}

    def test_review(self):
        """验证选片列表、权限与标记。"""
        c = self.client
        self.assertEqual(c.get("/").status_code, 200)
        self.assertEqual(c.get("/list").json()["stats"]["pending"], 3)
        self.assertEqual(c.post("/mark/a/keep").status_code, 422)
        self.assertTrue(c.post("/mark/a/keep", headers=self.headers).json())
        self.assertEqual(c.get("/list?status=keep").json()["item"]["id"], "a")
        c.post("/mark/a/pending", headers=self.headers)
        self.assertEqual(c.get("/list").json()["stats"]["pending"], 3)

    @patch.object(svc, "available", return_value=True)
    def test_draw(self, _):
        """验证试抽避开近期图片。"""
        c = self.client
        self.assertEqual(svc.send_photo(), [])
        for key in ("a/keep", "b/favorite", "c/exclude"):
            c.post("/mark/"+key, headers=self.headers)
        picks = [c.post("/draw", headers=self.headers).json()[0] for _ in range(3)]
        self.assertEqual(set(picks[:2]), {"a","b"})
        self.assertEqual(picks[0], picks[2])
        self.assertEqual(set(svc.send_photo(3)), {"a","b"})

    def test_outside(self):
        """验证阻止路径越界。"""
        with self.assertRaises(ValueError):
            svc.safe_file("../other.jpg")


class IndexTests(unittest.TestCase):
    """使用内存数据库检查索引更新的状态与事务边界。"""

    def test_reindex(self):
        """刷新索引后保留收藏，空扫描和异常写入均不损坏原有路径。"""
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        svc.init(db)
        with db:
            svc.replace_index(db, [("a", "id", 1, 2)], [])
            svc.mark_photo(db, "id", "favorite")
        with db:
            svc.replace_index(db, [("b", "id", 1, 2)], [])
        self.assertEqual(db.execute("SELECT status FROM photos").fetchone()[0], "favorite")
        with self.assertRaises(ValueError), db:
            svc.replace_index(db, [], [])
        with self.assertRaises(sqlite3.IntegrityError), db:
            svc.replace_index(db, [("c", "id", 1, 2)] * 2, [])
        self.assertEqual(db.execute("SELECT path FROM files").fetchall(), [("b",)])
