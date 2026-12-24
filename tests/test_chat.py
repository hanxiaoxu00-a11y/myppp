"""test_chat：试聊核心逻辑的单元测试。

覆盖：回复旁白清理、/refs 仅手动查看、独立问候本地回复、人设提示词、四集合检索条数与阈值、
别名命中、最近 24 轮上下文窗口，以及 backend/style_store.py 的向量批次校验。
测试对象：scripts/chat.py、backend/style_store.py；百炼和 Milvus 均以 mock 替代，不访问真实服务。
"""
import unittest
from unittest.mock import patch
from scripts import chat
from backend import style_store


class ChatTest(unittest.TestCase):
    """聊天核心与向量校验。"""
    @patch.object(chat, "dashscope")
    def test_only_dialogue_in_history(self, api):
        """验证只保留可见正文。"""
        cases = [
            ("呀～来啦！\n（手机屏幕亮着，我刚把耳机线绕好，顺手戳了戳对话框）\n你好", "呀～来啦！\n你好"),
            ("啊？\n（停顿半秒，笑）\n我是阿蒲。\n（眨眨眼）\n你信吗？", "啊？\n我是阿蒲。\n你信吗？"),
            ("<think>草稿\n草稿</think>明天（周五）见", "明天（周五）见"),
        ]
        for raw, expected in cases:
            api.return_value = {"choices":[{"message":{"content":raw}}]}
            history = []
            self.assertEqual(chat.reply(history, "今天怎么样", []), expected)
            self.assertEqual(history[-1]["content"], expected)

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

    def test_greeting(self):
        """验证问候与实质问题的区分。"""
        with patch.object(chat, "dashscope") as api:
            history = []
            self.assertEqual(chat.reply(history, "蒲蒲早上好~~", []), "早啊～")
            api.assert_not_called()
            self.assertEqual(history[-1]["content"], "早啊～")
        self.assertIsNone(chat.greeting("蒲蒲早上好，三个瓜叫什么？"))
        self.assertEqual(chat.dialogue_only("早啊～（刚把咖啡杯从嘴边拿下来，还带着点热气）"), "早啊～")

    def test_persona_without_retrieval(self):
        """验证无检索时的人设。"""
        prompt = chat.build_prompt([])
        for term in ("始终保持友谊", "INFP", "瓜蛋、瓜裟、瓜鸹乐", "瓜皮"):
            self.assertIn(term, prompt)

    @patch.object(chat, "embed")
    def test_four_collections(self, embed):
        """验证四类集合的召回和阈值。"""
        from unittest.mock import Mock
        c = Mock()
        c.search.side_effect = [
            [[{"distance":0.61, "entity":{"text":"例句甲"}}]],
            [[{"distance":0.8, "entity":{"text":"接话乙", "pattern":"不外发"}}]],
            [[]], [[]],
        ]
        hits = chat.retrieve(c, "测试")
        embed.assert_called_once_with(["测试"])
        self.assertEqual([h["collection"] for h in hits], ["persona_style","dialogue_examples"])
        self.assertEqual([call.kwargs["limit"] for call in c.search.call_args_list], [3,1,4,100])
        prompt = chat.build_prompt(hits)
        self.assertIn("例句甲", prompt)
        self.assertIn("接话乙", prompt)
        self.assertNotIn("不外发", prompt)
        hits[1]["distance"] = 0.49
        self.assertNotIn("接话乙", chat.build_prompt(hits))
        self.assertNotIn("四十字", chat.build_prompt([]))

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
        hits = [{"entity":{"text":"例句甲"}, "distance":0.7},
                {"entity":{"text":"例句乙"}, "distance":0.1}]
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
