"""离线验证长期记忆，不访问用户数据库。"""
import unittest
from datetime import date
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from scripts import chat
from backend.application.long_term_memory import extract, recall
from backend.infrastructure.long_term_memory import MemoryStore


class MemoryTest(unittest.TestCase):
    """临时库和模拟模型。"""

    def test_cli(self):
        """重启、清空、更正、查看、禁用和删除。"""
        with TemporaryDirectory() as tmp, patch.object(chat, "ROOT", Path(tmp)), \
             patch.object(chat, "complete", return_value="好的") as model, \
             patch("builtins.print") as output, patch.object(chat.chat.user_profile, "current", return_value={}):
            def run(*args, mode="--memory"):
                """独立启动并取模型提示。"""
                with patch("sys.argv", ["chat", "--no-rag", mode, "--ask", *args]):
                    chat.main()
                return model.call_args.args[1][0]["content"]

            run("我喜欢喝咖啡")
            self.assertIn("用户喜欢喝咖啡", run("/new", "下午喝点什么好？"))
            self.assertNotIn("用户喜欢喝咖啡", run("我不喝咖啡了"))
            run("/memories")
            output.assert_any_call(2, "用户不喝咖啡")
            self.assertNotIn("用户不喝咖啡", run("喝点什么", mode="--no-memory"))
            self.assertIn("用户不喝咖啡", run("喝点什么"))
            self.assertNotIn("用户不喝咖啡", run("/forget 2", "喝点什么"))
            self.assertEqual(model.call_count, 6)

    def test_isolation(self):
        """角色隔离与跨年事件。"""
        with TemporaryDirectory() as tmp:
            db = MemoryStore(Path(tmp) / "test.sqlite")
            today = date(2026, 12, 31)
            db.save("甲", extract("我明天要面试，我生日是2月29日", today))
            self.assertFalse(db.entries("乙"))
            self.assertFalse(db.forget("乙", 1))
            self.assertEqual(recall(db.entries("甲"), "你好", {}, today), ["用户计划于2027-01-01参加面试"])
            self.assertEqual(recall(db.entries("甲"), "生日", {}, date(2027, 2, 1)), ["用户生日是2月29日"])

    def test_skip(self):
        """跳过问题、假设及无效日期。"""
        for text in ("我喜欢喝咖啡吗？", "如果我喜欢喝咖啡", "别记，我喜欢喝咖啡", "我的生日是2月30日"):
            self.assertFalse(extract(text, date.today()))

    def test_defaults(self):
        """批量聊天不建库，交互默认保存，存储异常仍可回复。"""
        with TemporaryDirectory() as tmp, patch.object(chat, "ROOT", Path(tmp)), \
             patch.object(chat, "complete", return_value="好的") as model, \
             patch("builtins.print"), patch.object(chat.chat.user_profile, "current", return_value={}):
            path = Path(tmp) / "storage" / "long_term.sqlite3"
            with patch("sys.argv", ["chat", "--no-rag", "--ask", "我喜欢喝咖啡"]):
                chat.main()
            self.assertFalse(path.exists())
            with patch("sys.argv", ["chat", "--no-rag"]), \
                 patch("builtins.input", side_effect=["我喜欢喝咖啡", "/quit"]):
                chat.main()
            self.assertEqual(MemoryStore(path).entries(chat.PU)[0][2], "用户喜欢喝咖啡")
            with patch.object(MemoryStore, "entries", side_effect=OSError), \
                 patch.object(MemoryStore, "save", side_effect=OSError), \
                 patch("sys.argv", ["chat", "--memory", "--no-rag", "--ask", "我喜欢喝茶"]):
                chat.main()
            self.assertEqual(model.call_count, 3)
