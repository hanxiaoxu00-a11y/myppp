"""test_tata：塔塔角色（塔拉撒里昂）的单元测试。

覆盖：各种“和塔塔聊天”语句的切换识别、提及“塔塔是谁”时不切换、会话内切回阿蒲与再次切换时的上下文恢复，
以及非阿蒲角色默认不检索 Milvus/不调用 Embedding。
"""
import io
import unittest
from unittest.mock import patch

from scripts import chat


class TataTest(unittest.TestCase):
    """塔塔角色。"""
    def test_switch(self):
        """验证直接切换。"""
        for text in ("我要和塔塔聊天", "我想跟塔塔聊会儿天", "让塔塔跟我聊天", "让我和塔塔聊天",
                     "我想和人鱼王聊天，可以吗？", "切换到塔塔人格", "/tata"):
            self.assertEqual(chat.switch_request(text), (chat.TATA, ""), text)
        self.assertEqual(chat.switch_request("我想和塔塔聊聊今天的事"), (chat.TATA, "聊聊今天的事"))
        self.assertEqual(chat.switch_request("切回阿蒲"), (chat.PU, ""))

    def test_mention(self):
        """验证第三人称提问不切换。"""
        for text in ("我不想和塔塔聊天", "塔塔是谁", "我想和塔塔聊天的时候怎么办", "你认识塔塔吗"):
            self.assertEqual(chat.switch_request(text), (None, text))
        self.assertTrue(any(h["entity"]["name"] == "塔拉撒里昂" for h in chat.character_hits("塔塔是谁")))

    def test_address_active_role(self):
        """点名当前角色只是在跟他说话，明确的切换命令仍然有效。"""
        class StubSearch:
            """替代 Milvus 检索：始终返回空结果。"""
            def __init__(self, connect, retrieve):
                """忽略连接工厂。"""
                pass
            def __call__(self, query, **options):
                """任何查询都返回空候选。"""
                return []
            def close(self):
                """无需释放资源。"""
                pass
        turns = ["蒲蒲，早上好", "/tata", "塔塔", "鱼大王，你在吗", "/pu"]
        result = {"choices": [{"message": {"content": "模型回复"}}]}
        with patch("sys.argv", ["chat", "--ask", *turns]), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "LazySearch", StubSearch), \
                patch.object(chat, "dashscope", return_value=result) as api:
            chat.main()
        self.assertEqual([c.kwargs["messages"][-1]["content"] for c in api.call_args_list],
                         [turns[0], turns[2], turns[3]])
        self.assertEqual(out.getvalue().count(chat.VOICES[chat.TATA]["hello"]), 1)
        self.assertTrue(out.getvalue().strip().endswith("阿蒲 > 嗯，我在。"))

    @patch.object(chat, "dashscope")
    def test_lore_context(self, api):
        """模型收到塔塔的身份、作品设定和共同边界，台词原样写入历史。"""
        history = []
        for text in ("人类的音乐才是最棒的", "你是猪头", "你送过谶什么？", "小说家呢"):
            raw = f"模型回复第{len(history) // 2 + 1}轮"
            api.return_value = {"choices": [{"message": {"content": raw}}]}
            hits = chat.character_hits(text, chat.TATA)
            self.assertEqual(chat.reply(history, text, hits, chat.TATA), raw)
            messages = api.call_args.kwargs["messages"]
            self.assertEqual(messages[1:], history[:-1])
            self.assertEqual(history[-1]["content"], raw)
            prompt = messages[0]["content"]
            self.assertIn("以塔拉撒里昂第一人称", prompt)
            self.assertIn("没有依据的情节不要补写", prompt)
            self.assertIn((chat.ROOT / "prompts/conversation.md").read_text(encoding="utf8"), prompt)
            self.assertIn("写出你们的蒲熠星", prompt)
            for hit in hits:
                self.assertIn(hit["entity"]["text"], prompt)

    def test_session(self):
        """验证切回后恢复上下文。"""
        class StubSearch:
            """替代 Milvus 检索：始终返回空结果。"""
            def __init__(self, connect, retrieve):
                """忽略连接工厂。"""
                pass
            def __call__(self, query, **options):
                """任何查询都返回空候选。"""
                return []
            def close(self):
                """无需释放资源。"""
                pass

        argv = ["chat", "--ask", "你好", "我要和塔塔聊天，今天累了", "你好", "切回阿蒲",
                "塔塔是谁", "/tata", "/rag", "接着说", "/new", "你好"]
        result = {"choices": [{"message": {"content": "收到"}}]}
        with patch("sys.argv", argv), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "LazySearch", StubSearch), \
                patch.object(chat, "dashscope", return_value=result) as api:
            chat.main()
        initial, first, second, pu, resumed, reset = [c.kwargs["messages"] for c in api.call_args_list]
        self.assertEqual(initial[-1]["content"], "你好")
        self.assertEqual([m["content"] for m in first[1:]], ["今天累了"])
        self.assertIn("以塔拉撒里昂第一人称", first[0]["content"])
        self.assertEqual(second[1], first[1])
        self.assertIn("以创作者视角", pu[0]["content"])
        self.assertEqual([m["content"] for m in pu[1:]], ["你好", "收到", "塔塔是谁"])
        self.assertEqual(resumed[1:4], second[1:])
        self.assertIn("人鱼歌王", resumed[0]["content"])
        self.assertNotIn("以下仅为", resumed[0]["content"])
        self.assertEqual(reset, initial)
        self.assertEqual(len(reset), 2)
        self.assertTrue(out.getvalue().strip().endswith("阿蒲 > 收到"))
        self.assertNotIn("已参考", out.getvalue())
