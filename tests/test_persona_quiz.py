"""校准脚本与聊天标记的离线集成测试。"""
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import chat, persona_quiz as quiz
from backend.infrastructure.persona_feedback import feedback_db, save_question
from backend.application.persona_quiz import parse_choice, parse_reasons


class QuizTest(unittest.TestCase):
    """只用临时库与模拟模型。"""

    def setUp(self):
        """隔离项目存储。"""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = feedback_db(self.root)
        self.conn = self.db.__enter__()
        self.addCleanup(self.db.__exit__, None, None, None)

    def test_choices(self):
        """排除字母映射回原选项，空白输入不算接受。"""
        order = [4, 2, 0, 1, 3]
        self.assertEqual(parse_choice("b、D", order), ("reject", [1, 2]))
        self.assertEqual(parse_choice("ALL", order), ("reject", list(range(5))))
        self.assertEqual(parse_choice("skip", order), ("skip", []))
        self.assertEqual(parse_choice("none", order), ("none", []))
        for bad in ("", "ABF", "XYZ"):
            with self.assertRaises(ValueError):
                parse_choice(bad, order)

    def test_reason_codes(self):
        targets = {"A": 4, "C": 0, "E": 1}
        self.assertEqual(parse_reasons("a2 C13 E6", targets),
                         {4: ["2"], 0: ["1", "3"], 1: ["6"]})
        self.assertEqual(parse_reasons("232", targets), {i: ["2", "3"] for i in targets.values()})
        self.assertEqual(parse_reasons("", targets), {})
        for bad in ("B2", "A8", "C", "A2 3", "0"):
            with self.assertRaises(ValueError):
                parse_reasons(bad, targets)

    def test_annotation_history(self):
        db = self.conn
        save_question(db, "你：今天真累。", list("甲乙丙丁戊"))
        q = db.execute("SELECT * FROM questions").fetchone()
        with patch.object(quiz, "complete") as model, patch("sys.stdout", new_callable=io.StringIO) as out, \
             patch.object(quiz.random, "shuffle", side_effect=lambda order: order.reverse()), \
             patch("builtins.input", side_effect=["ACE", "B1", "A2 C13 E6", "D", "AC",
                                                  "先歇会儿", "怎么啦", "有点困"]):
            quiz.ask(db, q)
            model.assert_not_called()
        with patch("sys.stdout", new_callable=io.StringIO) as out, \
             patch.object(quiz.random, "shuffle", return_value=None), \
             patch("builtins.input", side_effect=["ALL", "6", "", ""]):
            quiz.ask(db, q)
            self.assertNotIn("先歇会儿", out.getvalue())
            quiz.show(db, q)
            history = out.getvalue()
            self.assertIn("5. 戊\n     原因： 意思可以，但表达太 AI\n     改写： 先歇会儿", history)
            self.assertIn("3. 丙\n     原因： 不像他的性格、太刻意、太油腻\n     改写： 怎么啦", history)
            self.assertIn("有点困", history)
        self.assertEqual(db.execute("SELECT count(*) FROM attempt_annotations").fetchone()[0], 8)

    def test_legacy_and_rewrite_only(self):
        db = self.conn
        save_question(db, "你：我好困", list("甲乙丙丁戊"))
        quiz.record(db, 1, list(range(5)), [1], "reject", "旧备注")
        db.execute("DROP TABLE attempt_annotations")
        db.commit()
        with feedback_db(self.root) as reopened, patch("sys.stdout", new_callable=io.StringIO) as out:
            q = reopened.execute("SELECT * FROM questions").fetchone()
            with patch.object(quiz.random, "shuffle", return_value=None), \
                 patch("builtins.input", side_effect=["B", "", "B", "睡会儿", ""]):
                quiz.ask(reopened, q)
            quiz.show(reopened, q)
            self.assertIn("旧备注", out.getvalue())
            self.assertIn("2. 乙\n     改写： 睡会儿", out.getvalue())
            with self.assertRaises(ValueError):
                quiz.record(reopened, 1, list(range(5)), [0], "reject", "", rewrites={1: "不应写入"})
            self.assertEqual(reopened.execute("SELECT count(*) FROM attempts").fetchone()[0], 2)

    def test_retry(self):
        """原题重测不访问模型，历史判断不覆盖。"""
        save_question(self.conn, "今天累了", list("甲乙丙丁戊"))
        with patch.object(quiz, "ROOT", self.root), patch.object(quiz, "complete") as api, \
             patch("sys.stdout", new_callable=io.StringIO) as out, \
             patch("builtins.input", side_effect=["A", "", "", "心情差", "A", "", "", ""]), \
             patch.object(quiz.random, "shuffle", side_effect=[None, None]) as shuffle:
            with patch("sys.argv", ["quiz", "--retry", "1"]):
                quiz.main()
                shuffle.side_effect = lambda order: order.reverse()
                quiz.main()
            with patch("sys.argv", ["quiz", "--history", "1"]):
                quiz.main()
            self.assertIn("排除 1 心情差", out.getvalue())
            self.assertIn("排除 5", out.getvalue())
            self.assertIn("甲  [排除 → 未排除]", out.getvalue())
            self.assertIn("戊  [未排除 → 排除]", out.getvalue())
            api.assert_not_called()

    def test_mark(self):
        """真实入口重复标记与清空后标记不重复写入。"""
        with patch.object(chat, "ROOT", self.root), patch("builtins.print"), \
             patch.object(chat.chat.user_profile, "current", return_value={}), \
             patch.object(chat, "complete", return_value="原答") as model, \
             patch("sys.argv", ["chat", "--no-rag", "--ask", "/不像", "今天好累", "/不像", "/不像", "/new", "/不像"]):
            chat.main()
            model.assert_called_once()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM marks").fetchone()[0], 1)
        rows = [{"scene": f"我等了你{i}个小时了！", "options": list("甲乙丙丁戊")} for i in range(5)]
        with patch("builtins.print"), patch("builtins.input", return_value="n"), \
             patch.object(quiz, "complete", return_value=json.dumps(rows)) as api:
            self.assertEqual(len(quiz.generate(self.conn, 5)), 5)
            self.assertNotIn("今天好累", api.call_args.args[1][-1]["content"])
        with patch("builtins.print"), patch("builtins.input", return_value="y"), \
             patch.object(quiz, "complete", side_effect=[json.dumps([{"options":list("甲乙丙丁")}]),
                                                        json.dumps([dict(r, scene="新"+r["scene"]) for r in rows])]):
            ids = quiz.generate(self.conn, 5)
        q = self.conn.execute("SELECT * FROM questions WHERE mark_id=1").fetchone()
        self.assertEqual(len(ids), 5)
        self.assertEqual(json.loads(q["options"])[0], "原答")
        self.assertIn("今天好累", q["scene"])

    def test_invalid(self):
        """重复选项和缺失候选不能混入，补足有效题即可停止。"""
        rows = [{"scene": "无效", "options": list("甲甲乙丙丁")}, {},
                {"scene": "你怎么今天又迟到了？", "options": list("甲乙丙丁戊")}]
        with patch.object(quiz, "complete", side_effect=[json.dumps(rows), json.dumps([
                {"scene":f"我今天加班到{i}点了", "options":list("甲乙丙丁戊")} for i in range(4)])]) as api:
            self.assertEqual(len(quiz.generate(self.conn, 5)), 5)
            self.assertEqual(api.call_count, 2)

    def test_truncated_batch(self):
        from backend.infrastructure import ai
        rows = [{"scene": f"今天开了{i}个会，我快累趴了", "options": list("甲乙丙丁戊")}
                for i in range(5)]
        def response(raw, reason):
            return {"choices": [{"finish_reason": reason, "message": {"content": raw}}]}
        first = json.dumps(rows[:3])[:-1] + ',{"scene":"未完成'
        with patch.object(ai, "request", side_effect=[
            response(first, "length"), response(json.dumps(rows[3:]), "stop")]) as api, \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            ids = quiz.generate(self.conn, 5)
        self.assertEqual(len(ids), 5)
        self.assertIn("长度上限", out.getvalue())
        self.assertEqual(api.call_args_list[0].kwargs["max_tokens"], 4096)
        self.assertEqual(len(json.loads(api.call_args.kwargs["messages"][1]["content"])), 2)
        self.assertEqual(self.conn.execute("SELECT scene FROM questions ORDER BY id LIMIT 1")
                         .fetchone()[0], "你：" + rows[0]["scene"])

    def test_legacy_titles_and_invalid_json(self):
        from backend.application.persona_quiz import concrete_scene
        for title in quiz.TOPICS + ["你：认真讨论", "情景：好友争论"]:
            self.assertIsNone(concrete_scene(title))
        save_question(self.conn, "认真讨论", list("甲乙丙丁戊"))
        self.conn.execute("INSERT INTO attempts VALUES(NULL,1,'[]','[1]','reject','',datetime('now','-31 days'))")
        rows = [{"scene": f"你：我今天又被安排了{i}个任务", "options": list("甲乙丙丁戊")}
                for i in range(5)]
        with patch.object(quiz, "complete", side_effect=["bad", json.dumps(rows)]) as api, \
             patch("builtins.print"):
            ids = quiz.mixed_round(self.conn, 5)
        self.assertEqual(len(ids), 5)
        self.assertNotIn(1, ids)
        self.assertEqual(api.call_count, 2)
        self.assertEqual(self.conn.execute("SELECT scene FROM questions WHERE id=1").fetchone()[0], "认真讨论")

    def test_ten_and_error_messages(self):
        rows = [{"scene": f"我今天写了{i}页论文，你呢？", "options": list("甲乙丙丁戊")}
                for i in range(10)]
        with patch.object(quiz, "complete", side_effect=[json.dumps(rows), RuntimeError("HTTP 429")]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(len(quiz.generate(self.conn, 10)), 10)
            self.assertEqual(quiz.generate(self.conn, 5), [])
        self.assertIn("HTTP 429", out.getvalue())

    def test_topic_only_is_replaced_before_display(self):
        options = list("甲乙丙丁戊")
        rows = [{"scene": "认真讨论", "options": options}]
        rows.extend({"scene": f"我今天在地铁里站了{i}小时", "options": options}
                    for i in range(1, 5))
        replacement = {"scene": "你觉得我该为了涨薪搬去另一座城市吗？", "options": options}
        with patch.object(quiz, "complete", side_effect=[json.dumps(rows), json.dumps([replacement])]), \
             patch("sys.stdout", new_callable=io.StringIO) as out, patch("builtins.input", return_value="SKIP"):
            ids = quiz.generate(self.conn, 5)
            q = self.conn.execute("SELECT * FROM questions WHERE id=?", (ids[-1],)).fetchone()
            quiz.ask(self.conn, q)
        self.assertEqual(len(ids), 5)
        self.assertIn("你：" + replacement["scene"], out.getvalue())
        self.assertNotIn("认真讨论", out.getvalue())

    def test_due(self):
        """只抽满三十天的有效作答，重新作答后从最新时间起算。"""
        db = self.conn
        for days, status in [(31, "reject"), (30, "none"), (29, "reject"), (60, "skip"), (65, "reject")]:
            qid = save_question(db, str(days), list("甲乙丙丁戊"))
            db.execute("INSERT INTO attempts VALUES(NULL,?,'[]','[]',?,'',datetime('now',?))",
                       (qid, status, f"-{days} days"))
        quiz.record(db, 5, list(range(5)), [1], "reject", "")
        with patch.object(quiz, "generate", return_value=[6, 7, 8]) as fresh, \
             patch.object(quiz.random, "randint", return_value=2):
            self.assertCountEqual(quiz.mixed_round(db, 5), [1, 2, 6, 7, 8])
            fresh.assert_called_once_with(db, 3)
            quiz.record(db, 1, list(range(5)), [], "none", "")
            quiz.mixed_round(db, 5)
            fresh.assert_called_with(db, 4)
            quiz.record(db, 2, list(range(5)), [2], "reject", "")
            quiz.mixed_round(db, 5)
            fresh.assert_called_with(db, 5)

    def test_blind_round(self):
        """正常出题随机穿插一题，答题不显示固定编号、历史及复测标识。"""
        db = self.conn
        for scene in ("旧场景", "新一", "新二", "新三", "新四"):
            save_question(db, scene, list("甲乙丙丁戊"))
        db.execute("INSERT INTO attempts VALUES(NULL,1,'[]','[1]','reject','旧备注',datetime('now','-31 days'))")
        db.commit()
        with patch.object(quiz, "ROOT", self.root), patch("sys.argv", ["quiz", "--count", "5"]), \
             patch.object(quiz, "generate", return_value=[2, 3, 4, 5]), \
             patch.object(quiz.random, "shuffle", side_effect=lambda items: items.reverse()), \
             patch("builtins.input", side_effect=["B", "", "", "", "SKIP", "SKIP", "SKIP", "SKIP"]), \
             patch("sys.stdout", new_callable=io.StringIO) as out:
            quiz.main()
        text = out.getvalue()
        self.assertIn("[1/5] 旧场景", text)
        for hint in ("题 #", "复测", "旧备注"):
            self.assertNotIn(hint, text)
        rows = db.execute("SELECT rejected FROM attempts WHERE question_id=1 ORDER BY id")
        self.assertEqual([r[0] for r in rows], ["[1]", "[3]"])

    def test_weighted_draw(self):
        """时间与排除变化分别加权，跳过和换序无影响，抽后移除对应权重。"""
        db = self.conn
        for days, previous in [(30, "[1]"), (120, "[1]"), (30, "[]"), (120, "[2]")]:
            qid = save_question(db, f"{days}-{previous}", list("甲乙丙丁戊"))
            for age, status, rejected, order in [
                (180, "none" if previous == "[]" else "reject", previous, "[4,3,2,1,0]"),
                (days, "reject", "[1]", "[0,1,2,3,4]"),
                (1, "skip", "[]", "[0,1,2,3,4]")]:
                db.execute("INSERT INTO attempts VALUES(NULL,?,?,?,?,'',datetime('now',?))",
                           (qid, order, rejected, status, f"-{age} days"))
        observed = []

        def choose(population, weights, k):
            """记录每次抽取的实际权重并选中第二项。"""
            self.assertEqual(len(population), len(weights))
            observed.append([round(w, 3) for w in weights])
            return [1]

        with patch.object(quiz, "generate", return_value=[5, 6, 7]), \
             patch.object(quiz.random, "randint", return_value=2), \
             patch.object(quiz.random, "choices", side_effect=choose):
            self.assertCountEqual(quiz.mixed_round(db, 5), [2, 3, 5, 6, 7])
        self.assertEqual(observed, [[1, 2, 2, 4], [1, 2, 4]])

    def test_replace_all(self):
        """全排后同场景换新，拒绝标点改写，旧题号指向最新选项。"""
        db = self.conn
        save_question(db, "场景", list("甲乙丙丁戊"))
        db.execute("INSERT INTO attempts VALUES(NULL,1,'[]','[0,1,2,3,4]','reject','',datetime('now','-31 days'))")
        bad = json.dumps([{"options": ["甲！", "二", "三", "四", "五"]}])
        good = json.dumps([{"options": list("一二三四五")}])
        with patch.object(quiz, "complete", side_effect=[bad, good]) as api, \
             patch.object(quiz, "generate", return_value=[3, 4, 5, 6]):
            self.assertCountEqual(quiz.mixed_round(db, 5), [2, 3, 4, 5, 6])
            self.assertEqual(api.call_count, 2)
            self.assertEqual(quiz.retry_id(db, 1), 2)
            quiz.record(db, 2, list(range(5)), [0], "reject", "")
            self.assertCountEqual(quiz.mixed_round(db, 5), [3, 4, 5, 6])
        rows = db.execute("SELECT scene, options FROM questions ORDER BY id")
        self.assertEqual([(r[0], json.loads(r[1])) for r in rows],
                         [("场景", list("甲乙丙丁戊")), ("场景", list("一二三四五"))])

    def test_full_rejection_consent(self):
        """私聊全排拒绝重发或生成失败，均不返回旧题。"""
        db = self.conn
        db.execute("INSERT INTO marks(context) VALUES('[]')")
        save_question(db, "私聊", list("甲乙丙丁戊"), 1)
        quiz.record(db, 1, list(range(5)), list(range(5)), "reject", "")
        with patch("builtins.input", side_effect=["n", "y"]), patch("builtins.print"), \
             patch.object(quiz, "complete", side_effect=RuntimeError) as api:
            self.assertIsNone(quiz.retry_id(db, 1))
            api.assert_not_called()
            self.assertIsNone(quiz.retry_id(db, 1, manual=True))
            api.assert_called_once()
        self.assertEqual(db.execute("SELECT count(*) FROM questions").fetchone()[0], 1)

    def test_manual_new_version(self):
        """手动全选也触发换新，回看旧编号同时列出新旧两版。"""
        db = self.conn
        save_question(db, "测试", list("甲乙丙丁戊"))
        status, rejected = parse_choice("ABCDE", list(range(5)))
        quiz.record(db, 1, list(range(5)), rejected, status, "")
        with (patch.object(quiz, "ROOT", self.root), patch("sys.stdout", new_callable=io.StringIO) as out,
              patch.object(quiz, "complete", return_value=json.dumps([{"options": list("一二三四五")}])) as api,
              patch("builtins.input", side_effect=["y", "NONE", ""])):
            with patch("sys.argv", ["quiz", "--retry", "1"]):
                quiz.main()
            self.assertNotIn("甲", out.getvalue())
            with patch("sys.argv", ["quiz", "--history", "1"]):
                quiz.main()
            api.assert_called_once()
            self.assertIn("甲  [排除]", out.getvalue())
            self.assertIn("一  [可接受]", out.getvalue())
