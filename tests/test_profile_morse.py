"""test_profile_morse：人物资料卡片与摩斯码功能的单元测试。

覆盖：摩斯翻译请求识别（英文与双语回复）、汉字转拼音与点划输出、双语会话命令、
人物资料卡片按关键词匹配，以及生日、私人关系等不该由个人卡片回答的问题被挡下。
"""
import io
import sys
import unittest
from importlib.util import find_spec
from unittest.mock import patch

from backend import morse
from scripts import chat


class MorseTest(unittest.TestCase):
    """摩斯码与档案。"""
    def test_english(self):
        """验证英文编码。"""
        for text in ("i love you 用摩斯密码怎么说", "把 I LOVE YOU 转成摩尔斯电码", "用摩斯密码说 I love you", "/morse I LOVE YOU"):
            phrase = morse.translation_request(text)
            self.assertEqual(morse.encode(phrase), ".. / .-.. --- ...- . / -.-- --- ..-")
        self.assertEqual(morse.encode("SOS 420"), "... --- ... / ....- ..--- -----")
        self.assertIsNone(morse.translation_request("摩斯密码是什么"))
        self.assertIsNone(morse.mode_request("我喜欢中文和摩斯密码"))

    @unittest.skipUnless(sys.platform == "win32" or find_spec("pypinyin"), "需要拼音转写支持")
    def test_pinyin(self):
        """验证中文转写。"""
        self.assertEqual(morse.render("我爱你"), "我爱你\n.-- --- / .- .. / -. ..")
        self.assertEqual(morse.render("蒲熠星"), "蒲熠星\n.--. ..- / -.-- .. / -..- .. -. --.")
        self.assertEqual(morse.translation_request("用中文和摩斯密码双语回复晚安"), "晚安")
        self.assertIn("略过", morse.render("A🙂"))

    def test_session(self):
        """验证会话模式切换。"""
        argv = ["chat", "--ask", "用中文和摩斯密码双语回复", "你好", "/tata", "/pu",
                "/morse off", "/morse on", "/new", "早安", "/refs",
                "i love you 用摩斯密码怎么说", "/refs"]
        with patch("sys.argv", argv), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "client") as db, patch.object(chat, "dashscope") as api:
            api.side_effect = [{"choices": [{"message": {"content": msg}}]} for msg in ("下午好", "早安。")]
            chat.main()
        db.assert_not_called()
        self.assertEqual(api.call_count, 2)
        log = out.getvalue()
        self.assertIn("中文和摩斯码双语已开启", log)
        self.assertIn("塔塔 > 本王在。想跟我聊什么？\n阿蒲 > 嗯，我在。", log)
        self.assertIn("早安。\n  本轮没有引用资料", log)
        self.assertIn(".. / .-.. --- ...- . / -.-- --- ..-", log)

    def test_cards(self):
        """验证资料卡片命中边界。"""
        for q, topic in [("你学的什么专业", "求学"), ("你的品牌有哪些", "品牌"), ("狐狸精", "狐狸精"),
                         ("你怎么做选择", "选择"), ("你大学参加什么社团", "街舞")]:
            self.assertEqual(chat.profile_matches(q)[0]["topic"], topic)
        for q in ("今天是我生日", "我想学街舞", "塔塔的生日", "芈十四的生日", "生日快乐",
                  "我明天过生日", "14岁生日", "铃兰生日", "我刚考上研究生"):
            self.assertEqual(chat.profile_matches(q), [])
        question = "你和芈十四怎么样"
        self.assertEqual(chat.profile_matches(question), [])
        self.assertFalse(chat.lookup_query(question, []))
        self.assertIn(chat.SHISI["context"], chat.build_prompt([], text=question))
        for card in chat.CARDS:
            self.assertTrue(card["source"] and card["keys"] and card["reply"])
