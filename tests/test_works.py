"""作品检索的离线测试，检查来源、隔离、别名和候选是否进入提示词。"""
import unittest
from unittest.mock import Mock, patch
from backend import works as w
from scripts import chat


class WorksTests(unittest.TestCase):
    """作品检索。"""
    def test_materials(self):
        """验证来源、主键和引用边界。"""
        groups = w.build()
        self.assertEqual(set(groups), set(w.TABLES))
        for t, rows in groups.items():
            self.assertEqual(len(rows),len({r["id"] for r in rows}))
            for r in rows:
                self.assertTrue(r["source"] and r["text"])
                self.assertNotIn("个人笔记", w.passage(r))
                self.assertNotIn("爱在玉米田", w.passage(r))
        self.assertTrue(any(r["section"]=="歌词" for r in w.local_ranges()))

    def test_names(self):
        """验证标题别名消歧。"""
        self.assertEqual(w.titles("the way to die"), {"A Way To Die"})
        self.assertEqual(w.titles("卓别林的帽子"), {"卓别林的帽子"})
        self.assertEqual(w.titles("这花好香"), set())

    def test_ranking(self):
        """验证采纳和排序。"""
        db = Mock()
        db.search.side_effect = [[[dict(id="s",distance=.43,entity=dict(
            title="宇宙情歌",text="词曲测试证据",kind="曲目信息",source="song"))]], [[]]]
        with patch.object(chat,"embed", return_value=[[.1]]) as embedding:
            hits = chat.retrieve(db,"宇宙情歌由谁作词？",include_works=True)
            embedding.assert_called_once()
        self.assertEqual(db.search.call_count,2)
        self.assertEqual(db.search.call_args.args[0], chat.KNOWLEDGE)
        self.assertIn("词曲测试证据",chat.build_prompt(hits))
        hits[0]["skip"]=True
        self.assertNotIn("词曲测试证据",chat.build_prompt(hits))

    def test_decline_and_spoilers(self):
        """验证拒答与剧透过滤。"""
        db = Mock()
        db.search.return_value=[[]]
        self.assertEqual(w.search(db,"今天好累",[.1]),[])
        self.assertTrue(all(c.args[0]!=w.OC for c in db.search.call_args_list))
        books = next(c for c in db.search.call_args_list if c.args[0]==w.BOOKS)
        self.assertIn("读完再看",books.kwargs["filter"])
