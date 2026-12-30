"""临时库验证跨进程恢复和事实证据，不调用远程模型。"""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.infrastructure.long_term_memory import MemoryStore
from scripts import chat


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "storage" / "long_term.sqlite3"
        self.db = MemoryStore(self.path)

    def launch(self, *messages, flags=("--history", "--memory")):
        with patch.object(chat, "ROOT", self.root), patch("builtins.print") as output, \
             patch.object(chat.chat.user_profile, "current", return_value={}), \
             patch.object(chat, "complete", return_value="我喜欢喝茶") as model, \
             patch("sys.argv", ["chat", "--no-rag", *flags, "--ask", *messages]):
            chat.main()
            return model, output

    def test_restart(self):
        self.launch("我喜欢喝咖啡")
        model, output = self.launch("/source 1", "继续聊聊")
        self.assertIn("消息 #1", str(output.call_args_list))
        self.assertEqual([m["content"] for m in model.call_args.args[1][1:-1]],
                         ["我喜欢喝咖啡", "我喜欢喝茶"])
        self.assertEqual(len(self.db.entries(chat.PU)), 1)
        self.launch("/new")
        model, _ = self.launch("继续聊聊")
        self.assertEqual(len(model.call_args.args[1]), 2)
        self.assertEqual(self.db.sources(chat.PU, 1)[0][-1], "我喜欢喝咖啡")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM chat_message").fetchone()[0], 6)

    def test_switches(self):
        self.launch("我喜欢喝咖啡", flags=("--history", "--no-memory"))
        self.assertFalse(self.db.entries(chat.PU))
        model, _ = self.launch("我喜欢喝茶", flags=("--memory",))
        self.assertEqual(len(model.call_args.args[1]), 2)
        self.assertEqual(self.db.sources(chat.PU, 1), [])
        self.assertEqual(len(self.db.recent(chat.PU, 24)), 2)

    def test_roles_and_window(self):
        self.db.enable_history()
        for i in range(27):
            self.db.save("甲", {}, dialogue=(str(i), "好"))
        self.db.save("乙", {}, dialogue=("乙的话", "嗯"))
        rows = self.db.recent("甲", 24)
        self.assertEqual(len(rows), 48)
        self.assertEqual(rows[0]["content"], "3")
        self.assertEqual(self.db.recent("乙", 24)[0]["content"], "乙的话")
        self.db.new_session()
        self.assertFalse(self.db.recent("乙", 24))
        self.assertFalse(self.db.recent("甲", 24))

    def test_evidence(self):
        self.db.enable_history()
        for question in ("喜欢", "还是喜欢"):
            self.db.save("甲", {"咖啡": "喜欢"}, dialogue=(question, "好的"))
        self.assertEqual([r[-1] for r in self.db.sources("甲", 2)], ["喜欢", "还是喜欢"])
        self.assertIsNone(self.db.sources("乙", 2))
        self.db.save("甲", {"咖啡": "不喝", "茶": "喜欢"}, dialogue=("改喝茶了", "好"))
        for number in (3, 4):
            self.assertEqual([r[-1] for r in self.db.sources("甲", number)], ["改喝茶了"])
        self.db.forget("甲", 3)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT memory_id FROM memory_source").fetchall(), [(4,)])

    def test_legacy_backup(self):
        for role in ("甲", "乙"):
            self.db.save(role, {"饮料": role})
        self.assertEqual(self.db.sources("甲", 1), [])
        self.db.enable_history()
        self.db.enable_history()
        backup, = self.path.parent.glob("before-history-*.sqlite3")
        for role in ("甲", "乙"):
            self.assertEqual(MemoryStore(backup).entries(role), self.db.entries(role))
        self.assertEqual(self.db.sources("甲", 1), [])
        self.assertTrue(self.db.forget("甲", 1))
        restored = self.root / "restored.sqlite3"
        restored.write_bytes(backup.read_bytes())
        self.assertEqual(MemoryStore(restored).entries("甲"), [(1, "饮料", "甲")])

    def test_atomic_failure(self):
        self.db.enable_history()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.save("甲", {"无效": None}, dialogue=("不要留下半轮", "好"))
        self.assertFalse(self.db.recent("甲", 24))
