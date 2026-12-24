"""用隔离清单和模拟数据库验证增量构建、冲突保护和角色模型分配。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import yaml
from backend import works
from backend.config import MODELS, UniqueLoader
from backend.infrastructure import ai
from backend.pipeline import works as builder, knowledge
from backend.pipeline.cache import Manifest
from backend.pipeline.sync import sync


class IncrementalTests(unittest.TestCase):
    """测试不读取密钥，不创建数据库，不调用外部模型。"""

    def test_role(self):
        """单独指定塔塔的供应商，其他角色继续使用默认配置。"""
        api = Mock(return_value={"choices": [{"message": {"content": "收到"}}]})
        models = dict(MODELS["models"], demo={"provider": "ollama", "model": "local"})
        with patch.dict(MODELS, roles={"塔塔": "demo"}, models=models):
            ai.complete("塔塔", [], api)
            self.assertEqual(api.call_args.kwargs["provider"], "ollama")
            ai.complete("阿蒲", [], api)
            self.assertEqual(api.call_args.kwargs["model"], models[MODELS["default_model"]]["model"])
            with self.assertRaises(ValueError):
                ai.validate(["阿蒲"])
            with self.assertRaises(ValueError):
                ai.get_model("missing")
        with self.assertRaises(ValueError):
            yaml.load("a: 1\na: 2", Loader=UniqueLoader)

    def test_manifest(self):
        """清单跨进程复用，只有新增或修改的输入才执行切片函数。"""
        with TemporaryDirectory() as folder:
            first = Manifest("sample", Path(folder))
            first.reuse("原文", lambda: ["原文"])
            first.commit()
            second = Manifest("sample", Path(folder))
            generate = Mock(return_value=["新文"])
            self.assertEqual(second.reuse("原文", generate), ["原文"])
            second.reuse("新文", generate)
            generate.assert_called_once_with()

    def test_no_runtime_build(self):
        """查题名和排序的整个在线路径不得调用离线构建。"""
        db = Mock()
        db.search.return_value = [[]]
        with patch.object(builder, "build", side_effect=AssertionError):
            works.catalog.cache_clear()
            works.aliases.cache_clear()
            self.assertTrue(works.titles("卓别林的帽子"))
            works.search(db, "自由意志", [1.0])

    @patch("backend.pipeline.sync.embed")
    def test_incremental(self, embed):
        """只向量化新增正文，重复执行零写入，旧主键被修改或删除时停止。"""
        db = Mock()
        db.has_collection.return_value = True
        db.describe_collection.return_value = {"description": "v1"}
        rows = [{"id": "1", "text": "旧"}]
        saved = {"1": dict(rows[0], embedding=[1.0] * 1024)}
        db.get.side_effect = lambda table, ids, **kw: [saved[k] for k in ids if k in saved]
        db.query.side_effect = lambda *a, **kw: [{"count(*)": len(saved)}]
        db.insert.side_effect = lambda table, data: saved.update((r["id"], r) for r in data)
        embed.return_value = [[2.0] * 1024]
        args = db, {"t": rows}, "v1", Mock(), lambda r: r["text"]
        sync(*args, allow=True)
        embed.assert_not_called()
        db.insert.assert_not_called()
        rows.extend([{"id": "2", "text": "新"}, {"id": "3", "text": "新"}])
        with self.assertRaises(RuntimeError):
            sync(*args, allow=False)
        sync(*args, allow=True)
        sync(*args, allow=True)
        embed.assert_called_once_with(["新"])
        db.insert.assert_called_once()
        rows[0]["text"] = "变更"
        with self.assertRaises(ValueError):
            sync(*args, allow=True)
        rows.pop(0)
        with self.assertRaises(ValueError):
            sync(*args, allow=True)
        db.delete.assert_not_called()
        db.upsert.assert_not_called()

    def test_work_cache(self):
        """再构建只读旧清单，不调用歌曲、章节和行号切片函数。"""
        with TemporaryDirectory() as folder:
            cache = Manifest("works", Path(folder))
            expected = builder.build(cache)
            ranges = list(builder.local_ranges(cache))
            cache.commit()
            again = Manifest("works", Path(folder))
            with patch.object(builder, "song_rows", side_effect=AssertionError), \
                    patch.object(builder, "sections", side_effect=AssertionError):
                self.assertEqual(builder.build(again), expected)
                self.assertEqual(list(builder.local_ranges(again)), ranges)

    def test_post_cache(self):
        """第二次构建保留第一篇长文，只切分新增的一篇。"""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "datasets").mkdir()
            posts = [dict(id="a", weibo_id="1", raw_text="长文" * 250, source="official",
                          archive_time="2024-01-01T00:00:00", source_path="a.md", has_image=False, images=[])]
            with patch.object(knowledge, "ROOT", root), \
                    patch.object(knowledge, "Manifest", lambda name: Manifest(name, root)), \
                    patch.object(knowledge, "read_records", return_value=(posts, [])), \
                    patch.object(knowledge, "chunks", wraps=knowledge.chunks) as split, patch("builtins.print"):
                first = knowledge.build()
                self.assertGreater(len(first), 1)
                split.reset_mock()
                posts.append(dict(posts[0], id="b", weibo_id="2", raw_text="这次只添加一篇新文"))
                self.assertEqual(knowledge.build()[:len(first)], first)
                split.assert_called_once_with("这次只添加一篇新文")

    def test_bad_completion(self):
        """模型响应异常不写入对话，也不会自动改用另一供应商。"""
        from backend.application.chat import reply
        history = []
        api = Mock(return_value={"choices": []})
        with self.assertRaises(RuntimeError):
            reply(history, "今天过得怎么样", [], complete=lambda r, m: ai.complete(r, m, api))
        self.assertEqual(history, [])
        api.assert_called_once()

    def test_existing_knowledge(self):
        """没有清单时仍能从旧 JSONL 复用完整的切片，不复用残缺切片。"""
        import json
        with TemporaryDirectory() as folder:
            snapshot = Path(folder) / "knowledge-sample"
            snapshot.mkdir()
            rows = [dict(id="a_0", text="甲", chunk_index=0, chunk_count=2),
                    dict(id="a_1", text="乙", chunk_index=1, chunk_count=2),
                    dict(id="b_0", text="缺", chunk_index=0, chunk_count=2)]
            (snapshot / "chunks.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf8")
            self.assertEqual(knowledge.prior_chunks(Path(folder)), {"甲乙": ["甲", "乙"]})
