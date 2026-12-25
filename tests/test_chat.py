"""test_chat：试聊核心逻辑的单元测试。

覆盖：回复旁白清理、/refs 仅手动查看、问候交给模型、人设提示词、事实检索与样本隔离、
别名命中、最近 24 轮上下文窗口，以及 backend/style_store.py 的向量批次校验。
测试对象：scripts/chat.py、backend/style_store.py；百炼和 Milvus 均以 mock 替代，不访问真实服务。
"""
import unittest
from unittest.mock import patch
from scripts import chat
from backend import style_store
from backend.config import SETTINGS


class ChatTest(unittest.TestCase):
    """聊天核心与向量校验。"""
    @patch.object(chat, "dashscope")
    def test_only_dialogue_in_history(self, api):
        """验证只清除思考标签，保留可见正文和句中括号。"""
        cases = [
            ("<think>草稿\n草稿</think>明天（周五）见", "明天（周五）见"),
            ("<THINK>想一想</think>嗯。", "嗯。"),
            ("我喜欢这部电影（动作片）。", "我喜欢这部电影（动作片）。"),
            ("（周五）见！", "（周五）见！"),
            ("早啊～（刚把咖啡杯从嘴边拿下来）", "早啊～（刚把咖啡杯从嘴边拿下来）"),
        ]
        for raw, expected in cases:
            api.return_value = {"choices":[{"message":{"content":raw}}]}
            history = []
            self.assertEqual(chat.reply(history, "今天怎么样", []), expected)
            self.assertEqual(history[-1]["content"], expected)

    @patch.object(chat, "dashscope")
    def test_empty_reply(self, api):
        """模型没有给出正文时不拼接替代台词，不写回历史。"""
        api.return_value = {"choices": [{"message": {"content": "<think>草稿</think>"}}]}
        history = []
        with self.assertRaises(chat.EmptyReply):
            chat.reply(history, "早上好", [])
        self.assertEqual(history, [])
        api.assert_called_once()

    def test_refs_on_request_only(self):
        """验证显式请求才展示来源。"""
        from io import StringIO
        hit = dict(collection=chat.INTERACTIONS, id="hit", distance=0.7,
                   entity=dict(pattern="接话", text="示例"))
        with patch.object(chat, "client"), patch.object(chat, "retrieve", return_value=[hit]), \
             patch.object(chat, "reply", return_value="你好"), patch("sys.stdout", new_callable=StringIO) as out, \
             patch("sys.argv", ["chat", "--refs", "--ask", "宇宙情歌是谁作词的", "/refs"]):
            chat.main()
        self.assertEqual(out.getvalue().count("已参考"), 1)

    @patch.object(chat, "dashscope")
    def test_greeting(self, api):
        """连续问候分别调用模型，历史保留完整对话，带问题时仍可检索。"""
        history = []
        for raw in ("第一条模型回复", "第二条模型回复"):
            api.return_value = {"choices": [{"message": {"content": raw}}]}
            self.assertEqual(chat.reply(history, "蒲蒲早上好~~", []), raw)
            self.assertEqual(history[-1]["content"], raw)
        self.assertEqual(api.call_count, 2)
        self.assertEqual(api.call_args.kwargs["messages"][1:], history[:-1])
        self.assertEqual(chat.dialogue_only("<think>嗯</think>早啊～"), "早啊～")

    @patch.object(chat, "dashscope")
    def test_persona_without_retrieval(self, api):
        """关闭检索时，默认角色和切回阿蒲后的模型请求都带上配置中的完整人设。"""
        api.return_value = {"choices": [{"message": {"content": "收到"}}]}
        argv = ["chat", "--no-rag", "--ask", "你好", "/tata", "你好", "/pu", "接着聊"]
        with patch("sys.argv", argv), patch("builtins.print"), patch.object(chat, "client") as db:
            chat.main()
        db.assert_not_called()
        self.assertEqual(api.call_count, 3)
        for call, role in zip(api.call_args_list, (chat.PU, chat.TATA, chat.PU)):
            path = chat.ROOT / "prompts" / SETTINGS["personas"][role]
            system = call.kwargs["messages"][0]
            self.assertEqual(system["role"], "system")
            self.assertTrue(system["content"].startswith(path.read_text(encoding="utf-8-sig")))

    @patch.object(chat, "embed")
    def test_four_collections(self, embed):
        """语气和接话材料与背景分区，低分、内部标记不外发，OC 不混入阿蒲的样本。"""
        from unittest.mock import Mock
        c = Mock()
        row = dict(source="official", original_date="2024", text="背景甲", weibo_id="1")
        c.search.side_effect = [
            [[dict(distance=0.61, entity={"text": "微博短句"})]],
            [[dict(distance=0.8, entity={"text": "匿名场景", "pattern": "内部标记"})]],
            [[dict(distance=0.61, entity=row), dict(distance=0.59, entity=dict(row, text="背景乙", weibo_id="2"))]],
            [[]],
        ]
        hits = chat.retrieve(c, "测试")
        embed.assert_called_once_with(["测试"])
        self.assertEqual([(call.args[0], call.kwargs["limit"]) for call in c.search.call_args_list],
                         [(chat.TABLE, 3), (chat.INTERACTIONS, 1), (chat.KNOWLEDGE, 4), (chat.MEMES, 100)])
        prompt = chat.build_prompt(hits)
        voice, background = prompt.split("历史背景，仅在相关时参考")
        for sample in ("微博短句", "匿名场景"):
            self.assertIn(sample, voice)
            self.assertNotIn(sample, background)
            self.assertNotIn(sample, chat.build_prompt(hits, chat.TATA))
        self.assertIn("背景甲", background)
        self.assertNotIn("背景乙", prompt)
        self.assertNotIn("内部标记", prompt)
        hits[1]["distance"] = 0.49
        self.assertNotIn("匿名场景", chat.build_prompt(hits))

    @patch.object(chat, "embed")
    def test_alias(self, embed):
        """验证别名与来源去重。"""
        from unittest.mock import Mock
        c = Mock()
        row = dict(text="猫名\n示例", terms="三个瓜 瓜瓜家族", original_date="2024", source="official", weibo_id="1")
        hit = dict(distance=0.9, entity=row)
        weak = dict(distance=0.59, entity=dict(row, text="无关内容", weibo_id="2"))
        c.search.side_effect = [[[hit]], [[]], [[hit, weak]], [[dict(hit,distance=0.2)]]]
        hits = chat.retrieve(c, "三个瓜")
        self.assertEqual([h["collection"] for h in hits if chat.selected(h)], [chat.MEMES])
        prompt = chat.build_prompt(hits)
        self.assertEqual(prompt.count("猫名\\n示例"), 1)
        self.assertNotIn("无关内容", prompt)

    @patch.object(chat, "dashscope")
    def test_context(self, api):
        """验证最近问答窗口。"""
        api.return_value = {"choices":[{"message":{"content":"土豆。"}}]}
        hits = [dict(collection=chat.KNOWLEDGE, distance=score,
                     entity=dict(text=text, source="official", original_date="2024", weibo_id=text))
                for text, score in [("例句甲", 0.7), ("例句乙", 0.1)]]
        history = []
        for i in range(chat.HISTORY_TURNS+1):
            chat.reply(history, str(i), hits)
        messages = api.call_args.kwargs["messages"]
        self.assertIn("例句甲", messages[0]["content"])
        self.assertNotIn("例句乙", messages[0]["content"])
        self.assertEqual(messages[-3]["content"], str(chat.HISTORY_TURNS-1))
        self.assertEqual(len(history), 2*chat.HISTORY_TURNS)
        self.assertEqual(history[0]["content"], "1")

    @patch.object(style_store, "dashscope")
    def test_embed(self, api):
        """验证向量顺序和数量。"""
        api.return_value = {"data":[{"index":1,"embedding":[2.]*1024},
                                    {"index":0,"embedding":[1.]*1024}]}
        self.assertEqual(style_store.embed(["甲","乙"])[0][0], 1.)
        with self.assertRaises(ValueError):
            style_store.embed(["甲"])
