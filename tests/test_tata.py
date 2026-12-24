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

    def test_session(self):
        """验证切回后恢复上下文。"""
        argv = ["chat", "--ask", "你好", "我要和塔塔聊天，今天累了", "你好", "切回阿蒲",
                "塔塔是谁", "/tata", "/rag", "接着说", "/new", "你好"]
        result = {"choices": [{"message": {"content": "收到"}}]}
        with patch("sys.argv", argv), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "client") as client, patch.object(chat, "embed") as embed, \
                patch.object(chat, "dashscope", return_value=result) as api:
            chat.main()
        client.assert_not_called()
        embed.assert_not_called()
        first, second, pu, resumed = [c.kwargs["messages"] for c in api.call_args_list]
        self.assertEqual([m["content"] for m in first[1:]], ["今天累了"])
        self.assertIn("以塔拉撒里昂第一人称", first[0]["content"])
        self.assertEqual(second[1], first[1])
        self.assertIn("以创作者视角", pu[0]["content"])
        self.assertEqual([m["content"] for m in pu[1:]], ["你好", "你好呀。", "塔塔是谁"])
        self.assertEqual(resumed[1:4], second[1:])
        self.assertIn("人鱼歌王", resumed[0]["content"])
        self.assertNotIn("以下仅为", resumed[0]["content"])
        self.assertTrue(out.getvalue().strip().endswith("阿蒲 > 你好呀。"))
        self.assertNotIn("已参考", out.getvalue())
