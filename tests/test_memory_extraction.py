"""V2.3 离线验收。"""
import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.application.long_term_memory import candidate, category, classify, extract
from backend.infrastructure.long_term_memory import MemoryStore
from scripts import chat

TEXTS = ["我希望难过时有人陪我，不想听人讲道理", "我上次毕业旅行去了成都",
         "我每次面试前都会焦虑", "我下周要去医院复查", "我的专业是数学"]
TAGS = [("关系", "陪我"), ("情景", "毕业旅行"), ("情绪", "面试"), ("待办", "复查"), ("基础", "数学")]


class ExtractionTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = MemoryStore(self.root / "storage" / "long_term.sqlite3")
        self.calls = []

    def run_chat(self, *texts, fail=False, batch=True):
        def generate(role, messages, transport=None):
            if not messages[0]["content"].startswith("只做用户记忆"):
                return "角色回复，不能当作用户事实"
            records = json.loads(messages[1]["content"])
            self.calls.append(records)
            if fail:
                raise RuntimeError("离线模拟")
            return json.dumps([dict(id=row["id"], category=kind, key=key)
                               for row, (kind, key) in zip(records, TAGS)])

        flags = ["--extract-memory"] if batch else []
        with patch.object(chat, "ROOT", self.root), patch.object(chat, "complete", generate), \
             patch.object(chat.chat.user_profile, "current", return_value={}), patch("builtins.print"), \
             patch("sys.argv", ["chat", "--history", "--memory", "--no-rag", *flags, "--ask", *texts]):
            chat.main()

    def test_filter(self):
        for text in ("哈哈哈哈", "我今天喝了杯咖啡", "我今天心情不好", "我今天有点难过", "我最近很忙吗？",
                     "不要记，我打算辞职", "假如我喜欢喝茶", "我最近的密码是abcd",
                     "我生日是2月30日", "别保存我下个月要去旅游"):
            self.assertFalse(candidate(text), text)
            self.assertFalse(extract(text, date.today()), text)
        self.assertTrue(all(map(candidate, TEXTS)))

    def test_restart_and_seven_categories(self):
        self.run_chat("我喜欢喝咖啡", "我最近在学Python", "哈哈哈哈", *TEXTS[:4])
        self.assertFalse(self.calls)
        self.run_chat(TEXTS[4])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual([r["text"] for r in self.calls[0]], TEXTS)
        rows = self.store.entries(chat.PU)
        self.assertEqual({category(t) for _, t, _ in rows}, {"基础","偏好","情景","目标","情绪","关系","待办"})
        for number, _, fact in rows:
            source = self.store.sources(chat.PU, number)
            self.assertEqual(len(source), 1)
            if fact.startswith("用户原话："):
                self.assertEqual(source[0][-1], fact[5:])
        self.run_chat("/memories")
        self.assertEqual(len(self.calls), 1)

    def test_failure_and_opt_in(self):
        self.run_chat(*TEXTS, fail=True)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.store.entries(chat.PU))
        self.run_chat(*TEXTS, batch=False)
        self.assertEqual(len(self.calls), 1)
        self.run_chat("/memories")
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(len(self.store.entries(chat.PU)), 5)

    def test_two_batches_and_remainder(self):
        self.run_chat(*TEXTS, *TEXTS, TEXTS[0])
        self.assertEqual([len(batch) for batch in self.calls], [5, 5])
        self.assertEqual(len(self.store.entries(chat.PU)), 5)
        self.run_chat(*TEXTS[1:])
        self.assertEqual(len(self.calls), 3)

    def test_interactive_defaults_and_overrides(self):
        cases = [
            ([], True, True, True),
            (["--no-history"], True, False, False),
            (["--no-memory"], False, True, False),
            (["--no-extract-memory"], True, True, False),
            (["--no-memory", "--no-history"], False, False, False),
        ]
        for index, (flags, facts, history, batch) in enumerate(cases):
            root = self.root / str(index)
            db = MemoryStore(root / "storage" / "long_term.sqlite3")
            with self.subTest(flags=flags), patch.object(chat, "ROOT", root), \
                 patch.object(chat.chat.user_profile, "current", return_value={}), \
                 patch.object(chat, "complete", return_value="好的") as model, \
                 patch("builtins.print"), patch("builtins.input", side_effect=[
                     "我喜欢喝茶", TEXTS[0], "/quit"]), patch("sys.argv", ["chat", *flags, "--no-rag"]):
                chat.main()
                self.assertEqual(model.call_count, 2)
                self.assertEqual(bool(db.entries(chat.PU)), facts)
                self.assertEqual(db.path.exists(), history or facts)
                if history:
                    self.assertEqual(len(db.recent(chat.PU, 24)), 4)
                if db.path.exists():
                    db.enable_history()
                    self.assertEqual(bool(db.recent(chat.PU, 24)), history)
                    db.enable_queue()
                    self.assertEqual(bool(db.claim(1)), batch)

    def test_requires_both_switches(self):
        for flags in (["--no-memory", "--history"], ["--memory", "--no-history"]):
            with patch.object(chat, "ROOT", self.root), patch("sys.stderr"), \
                 patch("sys.argv", ["chat", *flags, "--extract-memory"]), self.assertRaises(SystemExit):
                chat.main()
        self.assertFalse(self.store.path.exists())

    def test_reordered_key_uses_only_original_words(self):
        batch = [(7, "我的专业是环境工程"), (9, "我每次坐飞机都会紧张得手心出汗")]
        def choose(first, second):
            return classify(batch, lambda _: json.dumps([
                dict(id=7, category="基础", key=first),
                dict(id=9, category="情绪", key=second)]))
        self.assertEqual(choose("环境工程专业", "坐飞机紧张出汗"),
                         {7: "基础/环境工程", 9: "情绪/坐飞机"})
        for wrong in ("环境工程博士", "环境工程紧张", "环专境业", "环境/工程", None):
            self.assertEqual(choose(wrong, "紧张"), {9: "情绪/紧张"})

    def test_untrusted_output(self):
        batch = list(enumerate(TEXTS))
        bad = [dict(id=99, category="关系", key="陪我"), dict(id=1, category="情景", key="北京"),
               dict(id=2, category="医疗", key="焦虑"), dict(id=3, category="待办", key="复查", fact="编造"),
               dict(id=True, category="情景", key="成都")]
        with self.assertRaises(ValueError):
            classify(batch, lambda _: json.dumps(bad))
        with self.assertRaises(ValueError):
            classify(batch, lambda _: "不是 JSON")

    def test_role_lease_conflict_and_repeat(self):
        db = self.store
        db.enable_history()
        db.enable_queue()
        for role in ("甲", "乙"):
            for text in TEXTS[:3]:
                db.save(role, {}, dialogue=(text, "答"), enqueue=True)
        self.assertIsNone(db.claim(5))
        db.save("甲", {"关系/陪我": "旧说法"})
        for text in TEXTS[1:3]:
            db.save("甲", {}, dialogue=(text, "答"), enqueue=True)
        token, role, batch = db.claim(5)
        self.assertEqual(role, "甲")
        self.assertIsNone(db.claim(5))
        with self.assertRaises(ValueError):
            db.finish(token, "乙", batch, {})
        with self.assertRaises(ValueError):
            db.finish(token, role, batch[:-1], {})
        db.finish(token, role, batch, {batch[0][0]: "关系/陪我", batch[1][0]: "情景/成都",
                                       batch[3][0]: "情景/成都"})
        rows = db.entries(role)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1][-1], "旧说法")
        self.assertEqual(len(db.sources(role, rows[0][0])), 2)
        self.assertEqual(len(db.entries(role, include_pending=True)), 3)
        self.assertFalse(db.entries("乙"))
