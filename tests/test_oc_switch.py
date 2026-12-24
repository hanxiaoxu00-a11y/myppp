"""test_oc_switch：角色切换的单元测试。

覆盖：切换语句识别（含否定、提问等不应切换的情况）、七个虚构角色和塔塔均可进入并带上各自第一人称人设、
各角色之间上下文隔离、/new 清空上下文；测试中不访问 Milvus 和百炼。
"""
import io
import unittest
from unittest.mock import patch

from scripts import chat


class SwitchTests(unittest.TestCase):
    """角色切换。"""
    def test_shortcuts_and_menu(self):
        """验证命令与菜单一致。"""
        commands = ["/jinxing", "/duyi", "/tata", "/chen", "/linglan", "/saiboen", "/siwode"]
        roles = ["烬行", "度漪", "塔塔", "谶", "铃兰", "赛博恩", "斯沃德"]
        with patch("sys.argv", ["chat", "--ask", "/oc"]), patch("sys.stdout", new_callable=io.StringIO) as out:
            chat.main()
        banner, menu = out.getvalue().split("\n", 1)
        self.assertIn("/oc", banner)
        self.assertNotIn("/tata", banner)
        for command, role in zip(commands, roles):
            self.assertIn(command, menu)
            self.assertEqual(chat.switch_request(command + " 在吗"), (role, "在吗"))
            for name in chat.ALIASES[role]:
                self.assertIn(name, menu)
                self.assertEqual(chat.switch_request(name), (role, ""))
                self.assertEqual(chat.switch_request(name + "，你好"), (role, "你好"))

    def test_common_words(self):
        """验证普通词语境判定。"""
        for text in ("猫猫吃饭了吗", "我家猫猫的照片", "我们队长的生日", "酒吧老板今天没开门"):
            self.assertIsNone(chat.switch_request(text)[0])
            self.assertFalse(chat.character_hits(text))
        for name in ("队长", "酒吧老板", "最后一个古人类", "人鱼大王", "半兽人", "猫猫"):
            self.assertIn(name, chat.BY_ALIAS)
            self.assertTrue(chat.character_hits(name + "是谁"))

    def test_names(self):
        """验证名字和别名识别。"""
        self.assertEqual(set(chat.PROFILES), {"塔塔", "烬行", "赛博恩", "度漪", "铃兰", "斯沃德", "谶"})
        for role, names in chat.ALIASES.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertEqual(chat.switch_request(f"我要和{name}聊天"), (role, ""))
                    self.assertEqual(chat.switch_request(f"/oc {name} 你好"), (role, "你好"))
                    self.assertEqual(chat.switch_request(f"{name}是谁"), (None, f"{name}是谁"))

    def test_intents(self):
        """验证切换意图。"""
        for text, role in [("我想问一下阿毛，你好", "谶"), ("铃兰，换麦伦大侠，今天好吗", "斯沃德"),
                           ("阿毛，你在吗", "谶"), ("切换到lynphredil", "铃兰")]:
            self.assertEqual(chat.switch_request(text)[0], role)
        for text in ["我不想和铃兰聊天", "一语成谶", "铃兰花怎么养", "我想问谶是谁", "阿蒲，你知道谶吗"]:
            self.assertNotIn(chat.switch_request(text)[0], chat.PROFILES)

    def test_all_roles(self):
        """验证各角色历史隔离与重置。"""
        roles = list(chat.PROFILES)
        argv = ["chat", "--ask", "/oc", *[f"我想和{role}聊天，今天好吗" for role in roles],
                f"/oc {roles[0]} 刚才呢", "/new", f"/oc {roles[0]} 忘了吗"]
        result = {"choices": [{"message": {"content": "收到"}}]}
        with patch("sys.argv", argv), patch("sys.stdout", new_callable=io.StringIO), \
                patch.object(chat, "client") as client, patch.object(chat, "embed") as embed, \
                patch.object(chat, "dashscope", return_value=result) as api:
            chat.main()
        client.assert_not_called()
        embed.assert_not_called()
        requests = [call.kwargs["messages"] for call in api.call_args_list]
        self.assertEqual(len(requests), 9)
        for role, messages in zip(roles, requests):
            profile = chat.PROFILES[role]
            self.assertEqual(len(messages), 2)
            self.assertEqual(messages[-1]["content"], "今天好吗")
            self.assertIn(f"以{profile['name']}第一人称", messages[0]["content"])
            self.assertIn(profile["name"], chat.build_prompt([], role))
            for row in chat.OC_ROWS:
                if row["name"] == profile["name"]:
                    self.assertIn(row["text"], messages[0]["content"])
        self.assertEqual(len(requests[-2]), 4)
        self.assertEqual(len(requests[-1]), 2)

    def test_character_gender_without_retrieval(self):
        """验证关闭检索仍保留性别。"""
        # 无检索时仍需知道同伴的性别，不能只提供当前扮演角色的设定。
        for role in chat.PROFILES:
            with self.subTest(role=role):
                prompt = chat.build_prompt([], role)
                self.assertIn("均为男性", prompt)
                self.assertIn("不用‘她’", prompt)
                for profile in chat.PROFILES.values():
                    self.assertIn(profile["name"], prompt)
        self.assertNotIn("均为男性", chat.build_prompt([]))
        self.assertIn("均为男性", chat.build_prompt(chat.character_hits("度漪是谁")))

    @patch.object(chat, "dashscope")
    def test_gender_rule_with_incorrect_history(self, api):
        """验证历史误称后仍提示纠正。"""
        api.return_value = {"choices": [{"message": {"content": "度漪是男性，应该叫他。"}}]}
        history = [{"role": "user", "content": "人类的音乐就是全宇宙最棒的！"},
                   {"role": "assistant", "content": "我听她唱过。"}]
        chat.reply(history, "度漪是男的吗？", [], chat.TATA)
        messages = api.call_args.kwargs["messages"]
        self.assertIn("度漪", messages[0]["content"])
        self.assertIn("历史对话中的错误性别指代应纠正", messages[0]["content"])
        self.assertEqual(messages[2]["content"], "我听她唱过。")
