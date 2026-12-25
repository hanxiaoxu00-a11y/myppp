"""使用替身昵称验证初始资料、跨角色隔离和回喊偏好，不依赖个人配置文件。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from backend.application import user_profile
from backend.application.characters import ALIASES, PU, TATA
from backend.application.chat import reply, turn
from backend.application.prompts import build_prompt
from backend.infrastructure.memory import Session


class InitialProfileTests(unittest.TestCase):
    """昵称由本地配置提供，不能通过硬编码某一句对话来通过测试。"""

    def test_single_and_repeated_calls(self):
        """单独一句称呼使用自动回复，叠喊任意称呼都按声数对称回喊。"""
        model = Mock(side_effect=AssertionError("单独点名不应调用模型"))
        history = []
        profile = {"nickname": "小禾", "mirror_calls": {PU: "蒲"}, "suffix": "..."}
        with patch.object(user_profile, "current", return_value=profile):
            for text, expected in [("蒲蒲", "嗯,你说"), ("蒲蒲！", "嗯,你说"),
                                   ("蒲蒲，蒲蒲～", "小禾" * 4 + "..."), ("蒲" * 10, "小禾" * 10 + "..."),
                                   ("噗噗噗噗", "小禾小禾..."), ("阿蒲阿蒲阿蒲", "小禾小禾小禾..."),
                                   ("蒲熠星蒲熠星", "小禾小禾..."), ("蒲蒲", "嗯,你说")]:
                self.assertEqual(reply(history, text, [], PU, complete=model), expected)
                self.assertEqual(history[-2:], [{"role": "user", "content": text},
                                                {"role": "assistant", "content": expected}])
        model.assert_not_called()

    def test_mirror_call(self):
        """带正事的呼喊、其他角色和普通问候都走原先的模型路径。"""
        profile = {"nickname": "小禾", "mirror_calls": {PU: "蒲", TATA: "鱼王"}, "suffix": "～"}
        model = Mock(return_value="模型自己的回应")
        with patch.object(user_profile, "current", return_value=profile):
            for role, text in [(PU, "蒲蒲早安"), (PU, "蒲蒲蒲蒲，我有事想问你"), (TATA, "蒲蒲"), (TATA, "鱼王，鱼王！")]:
                self.assertEqual(reply([], text, [], role, complete=model), model.return_value)
                model.assert_called_with(role, [{"role": "system", "content": build_prompt([], role)},
                                                {"role": "user", "content": text}])
            self.assertEqual(model.call_count, 4)
            for role, unit in profile["mirror_calls"].items():
                prompt = build_prompt([], role)
                self.assertIn(f'"对方喊你的叠称单位": "{unit}"', prompt)
                self.assertIn('"回喊尾音": "～"', prompt)
                self.assertNotIn("小禾小禾", prompt)

    def test_initial_memory(self):
        """初次连喊留在历史，后续各角色都知道昵称。"""
        profile = {"nickname": "小禾", "mirror_calls": {PU: "蒲"}, "suffix": "..."}
        memory = Session()
        search = Mock(return_value=[])
        model = Mock(return_value="收到")

        def respond(*args):
            """用模拟模型捕获实际组装的请求。"""
            return reply(*args, complete=model)

        with patch.object(user_profile, "current", return_value=profile):
            answer, hits = turn(memory, PU, "蒲" * 10, False, search, respond)
            self.assertEqual((answer, hits), ("小禾" * 10 + "...", []))
            search.assert_not_called()
            turn(memory, PU, "蒲蒲蒲，知道我是谁吗？", True, search, respond)
            model.assert_called_once()
            self.assertEqual(search.call_args.args[0], "蒲蒲蒲，知道我是谁吗？")
            self.assertIn("小禾", model.call_args.args[1][0]["content"])
            self.assertEqual(model.call_args.args[1][-2]["content"], answer)
            for role in ALIASES:
                if role == PU:
                    memory.clear()
                turn(memory, role, "我叫什么？", False, search, respond)
                messages = model.call_args.args[1]
                self.assertEqual(len(messages), 2)
                self.assertIn("小禾", messages[0]["content"])
                self.assertEqual(messages[-1]["content"], "我叫什么？")

    def test_nickname_only(self):
        """只改本机 YAML 的昵称字段，重载后每个角色都看到新称呼。"""
        with TemporaryDirectory() as folder, patch.object(user_profile, "ROOT", Path(folder)), \
                patch("backend.config.ROOT", Path(folder)):
            config = Path(folder) / "config"
            config.mkdir()
            self.addCleanup(user_profile.current.cache_clear)
            for nickname in ("小禾", "小梨"):
                (config / "user.local.yaml").write_text(f"nickname: {nickname}\n", encoding="utf8")
                user_profile.current.cache_clear()
                for role in ALIASES:
                    prompt = build_prompt([], role)
                    self.assertIn(nickname, prompt)
                    self.assertNotIn("对方喊你的叠称单位", prompt)

    def test_optional_file(self):
        """新环境没有个人文件也能聊天，只有配置允许的字段才能进入系统提示词。"""
        with TemporaryDirectory() as folder, patch.object(user_profile, "ROOT", Path(folder)):
            user_profile.current.cache_clear()
            self.addCleanup(user_profile.current.cache_clear)
            self.assertEqual(user_profile.current(), {})
            self.assertNotIn("对话对象的昵称", build_prompt([]))
            config = Path(folder) / "config"
            config.mkdir()
            (config / "user.local.yaml").write_text("nickname: 小禾\nextra: 其他资料", encoding="utf8")
            user_profile.current.cache_clear()
            with patch("backend.config.ROOT", Path(folder)), self.assertRaises(ValueError):
                user_profile.current()
