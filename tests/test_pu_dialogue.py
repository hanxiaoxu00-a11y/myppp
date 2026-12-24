"""test_pu_dialogue：阿蒲日常对话规则的单元测试。

覆盖：被说“冷漠”时的语气反馈提示、普通一天的接话提示、关系别名的边界（14、十四等不被误判）、
独立问候走本地回复且不追加进模型上下文。
"""
import io
import unittest
from unittest.mock import patch

from scripts import chat


class PuDialogueTest(unittest.TestCase):
    """阿蒲日常对话。"""
    def test_v4_scope(self):
        """验证人设和角色隔离。"""
        persona = (chat.ROOT / "prompts/persona_v4.md").read_text(encoding="utf8")
        self.assertTrue(chat.build_prompt([]).startswith(persona))
        for rule in ("始终保持友谊", "别背台词", "先认真", "不编共同记忆", "不能因为一句话很巧"):
            self.assertIn(rule, persona)
        self.assertNotIn("4456112109529600", chat.build_prompt([]))
        for role in chat.PROFILES:
            self.assertNotIn("证人能改口供吗", chat.build_prompt([], role))

    def test_conversation_first(self):
        """验证日常不触发检索。"""
        turns = ["我明天要面试，叫我小梨就好", "今天上班好累啊", "我好喜欢宇宙情歌",
                 "幻想对白也超好听！", "你觉得我该怎么办", "陪我聊会儿吧", "你好", "今天怎么样",
                 "你喜欢奶茶吗", "我选了乌龙", "那就这么说好了", "记得我喜欢哪首歌吗",
                 "我明天要去做什么", "/new", "你还记得我吗"]
        with patch("sys.argv", ["chat","--ask",*turns]), patch("sys.stdout", new_callable=io.StringIO), \
             patch.object(chat,"client") as db, patch.object(chat,"embed") as embed, \
             patch.object(chat,"dashscope") as api:
            api.return_value = {"choices":[{"message":{"content":"收到"}}]}
            chat.main()
        db.assert_not_called()
        embed.assert_not_called()
        self.assertEqual(api.call_count, len(turns)-1)
        self.assertEqual(api.call_args_list[-2].kwargs["messages"][1]["content"], turns[0])
        self.assertEqual(len(api.call_args.kwargs["messages"]), 2)

    def test_followup(self):
        """验证追问沿用作品标题。"""
        history = [{"role":"user","content":"我今天和朋友去吃饭，路上一直在听宇宙情歌"}]
        self.assertEqual(chat.lookup_query("那这首歌是谁作词的？",history),
                         "《宇宙情歌》那这首歌是谁作词的？")
        for text in ["狐狸精的由来", "哪首歌里有草莓朗姆", "你的三个瓜叫什么", "你本科读的什么专业"]:
            self.assertTrue(chat.lookup_query(text, []))
        for text in ["我喜欢这本书", "你还记得我昨天提过哪本书吗", "不用查，我想听你说"]:
            self.assertFalse(chat.lookup_query(text,history))

    def test_card_is_context(self):
        """验证资料仅作上下文。"""
        row = dict(id="狐狸精", title="狐狸精", kind="用户整理", text="模拟外号资料",source="卡片")
        hit = dict(id="狐狸精", collection="persona_profile", rank=1, skip=False, entity=row)
        with patch("sys.argv", ["chat","--ask","狐狸精的由来"]), patch("sys.stdout", new_callable=io.StringIO) as out, \
             patch.object(chat,"client"), patch.object(chat,"retrieve",return_value=[hit]), \
             patch.object(chat,"dashscope") as api:
            api.return_value = {"choices":[{"message":{"content":"模拟自然回答"}}]}
            chat.main()
        self.assertIn("模拟外号资料",api.call_args.kwargs["messages"][0]["content"])
        self.assertIn("模拟自然回答",out.getvalue())
        self.assertNotIn("模拟外号资料",out.getvalue())

    def test_replay(self):
        """验证连续对话历史。"""
        argv = ["chat", "--ask", "hi", "好冷漠哦", "没有啊平平无奇的一天", "你和14怎么样", "/refs"]
        with patch("sys.argv", argv), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "client") as client, patch.object(chat, "embed") as embed, \
                patch.object(chat, "dashscope") as api:
            api.return_value = {"choices": [{"message": {"content": "模拟回复"}}]}
            chat.main()
        client.assert_not_called()
        embed.assert_not_called()
        first, second = [c.kwargs["messages"] for c in api.call_args_list]
        self.assertIn("反馈你刚才的语气", first[0]["content"])
        self.assertEqual(first[2]["content"], "哈喽～")
        self.assertIn("普通一天", second[0]["content"])
        self.assertEqual(second[-3]["content"], "好冷漠哦")
        self.assertIn("私人空间", out.getvalue())
        self.assertNotIn("已参考", out.getvalue())

    def test_aliases(self):
        """验证关系别名消歧。"""
        for name in ("14", "十四", "半十四", "花前一栗", "花前一粟"):
            self.assertIn("女性", chat.conversation_hint(f"{name}是谁？"))
            self.assertIn("私人空间", chat.local_reply(f"你跟 {name} 最近怎么样？"))
            self.assertIsNone(chat.local_reply(f"你跟{name}怎么样", chat.TATA))
        for text in ("14岁", "第十四首", "你和14个人", "14:30", "十四天", "你和140怎么样", "14号见"):
            self.assertFalse(chat.conversation_hint(text), text)
            self.assertIsNone(chat.local_reply(text), text)

    def test_greetings(self):
        """验证独立问候的范围。"""
        self.assertEqual(chat.local_reply("蒲蒲，Hi！"), "哈喽～")
        self.assertIsNone(chat.local_reply("hi，你在干嘛"))
        self.assertIsNone(chat.local_reply("Hi", chat.TATA))
