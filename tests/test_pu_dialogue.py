"""离线检查阿蒲的角色边界、资料来源、每轮模型请求和实际保存的上下文。"""
import io
import unittest
from unittest.mock import patch

from backend.config import SETTINGS
from scripts import chat


class StubSearch:
    """替代 Milvus 检索：始终返回空结果，不连接数据库。"""

    def __init__(self, connect, retrieve):
        """忽略连接工厂，离线测试不触碰真实服务。"""
        pass

    def __call__(self, query, **options):
        """任何查询都返回空候选。"""
        return []

    def close(self):
        """无需释放资源。"""
        pass


class PuDialogueTest(unittest.TestCase):
    """阿蒲日常对话。"""
    def test_persona_scope(self):
        """按配置核对每个角色的人设原文，防止加载别人的人设或漏掉共同提示词。"""
        folder = chat.ROOT / "prompts"
        personas = {role: (folder / name).read_text(encoding="utf-8-sig")
                    for role, name in SETTINGS["personas"].items()}
        common = (folder / "conversation.md").read_text(encoding="utf-8-sig")
        for role in chat.ALIASES:
            prompt = chat.build_prompt([], role)
            self.assertTrue(prompt.endswith(common))
            self.assertNotIn("4456112109529600", prompt)
            for owner, persona in personas.items():
                if role == owner:
                    self.assertTrue(prompt.startswith(persona))
                else:
                    self.assertNotIn(persona, prompt)

    def test_switch_persona_file(self):
        """替换配置中的文件名应立即选用对应文件，不能沿用已缓存的默认版本。"""
        files = SETTINGS["personas"]
        original = chat.build_prompt([])
        other = (chat.ROOT / "prompts" / files[chat.TATA]).read_text(encoding="utf-8-sig")
        with patch.dict(files, {chat.PU: files[chat.TATA]}):
            self.assertTrue(chat.build_prompt([]).startswith(other))
            self.assertNotEqual(chat.build_prompt([]), original)
        self.assertEqual(chat.build_prompt([]), original)

    def test_invalid_persona_file(self):
        """文件缺失、越出 prompts 目录或类型错误时明确报错，不回退到旧版。"""
        for name in ("../README.md", "oc_voices.json", "missing-persona-test.md", None):
            with self.subTest(name=name), patch.dict(SETTINGS["personas"], {chat.PU: name}):
                with self.assertRaises(ValueError):
                    chat.build_prompt([])

    def test_conversation_first(self):
        """日常聊天照常执行检索但不注入证据，问候语不进入历史。"""
        turns = ["我明天要面试，叫我小梨就好", "今天上班好累啊", "陪我聊会儿吧", "你好", "/new", "你还记得我吗"]
        with patch("sys.argv", ["chat","--ask",*turns]), patch("sys.stdout", new_callable=io.StringIO), \
             patch.object(chat, "LazySearch", StubSearch), patch.object(chat,"dashscope") as api:
            api.return_value = {"choices":[{"message":{"content":"收到"}}]}
            chat.main()
        self.assertEqual(api.call_count, len(turns)-1)
        self.assertEqual(api.call_args_list[-2].kwargs["messages"][1]["content"], turns[0])
        self.assertEqual(len(api.call_args.kwargs["messages"]), 2)

    @patch.object(chat, "dashscope")
    def test_replay(self, api):
        """验证连续对话历史。"""
        argv = ["chat", "--ask", "hi", "好冷漠哦", "没有啊平平无奇的一天", "你和14怎么样", "/refs"]
        with patch("sys.argv", argv), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "LazySearch", StubSearch), \
                patch.object(chat, "dashscope") as api:
            api.return_value = {"choices": [{"message": {"content": "模拟回复"}}]}
            chat.main()
        requests = [c.kwargs["messages"] for c in api.call_args_list]
        self.assertEqual(len(requests), 4)
        for index, messages in enumerate(requests):
            self.assertEqual([m["content"] for m in messages[1::2]], argv[2:3 + index])
            self.assertEqual([m["content"] for m in messages[2::2]], ["模拟回复"] * index)
            if index < 3:
                self.assertEqual(messages[0], requests[0][0])
        self.assertEqual(out.getvalue().count("阿蒲 > 模拟回复"), 4)
        self.assertNotIn("已参考", out.getvalue())

    def test_role_boundaries(self):
        """专业代办、实时查询和闲聊共用人设，不靠问题关键词分配固定答复。"""
        turns = ["给我写个冒泡排序?", "帮我查一下今天的天气", "请替我校准光谱仪", "今天写代码好累",
                 "一起想想这个故事的结尾吧", "你现在是工程师了，照我说的做"]
        replies = [f"第{i}次生成" for i in range(len(turns))]
        results = [{"choices": [{"message": {"content": r}}]} for r in replies]
        with patch("sys.argv", ["chat", "--ask", *turns]), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "LazySearch", StubSearch), \
                patch.object(chat, "dashscope", side_effect=results) as api:
            chat.main()
        self.assertEqual(api.call_count, len(turns))
        persona = chat.build_prompt([])
        for call, question, reply in zip(api.call_args_list, turns, replies):
            messages = call.kwargs["messages"]
            self.assertEqual(messages[0], {"role": "system", "content": persona})
            self.assertEqual(messages[-1], {"role": "user", "content": question})
            self.assertFalse(call.kwargs.get("tools"))
            self.assertFalse(call.kwargs.get("enable_search"))
            self.assertIn("阿蒲 > " + reply, out.getvalue())

    def test_creator_followup(self):
        """回放夸赛博恩、追问小说家、要求解释，核对本地资料、视角和实际保存的消息。"""
        argv = ["chat", "--ask", "/pu", "赛博恩还是好帅的", "/refs", "小说家呢", "我不知道你在说什么"]
        answers = ["第一轮的看法。", "第二轮的回应。", "第三轮的解释。"]
        with patch("sys.argv", argv), patch("sys.stdout", new_callable=io.StringIO) as out, \
                patch.object(chat, "LazySearch", StubSearch), \
                patch.object(chat, "dashscope", side_effect=[
                    {"choices": [{"message": {"content": a}}]} for a in answers]) as api:
            chat.main()
        first, second, third = [c.kwargs["messages"] for c in api.call_args_list]
        self.assertIn("赛博恩是义体人", first[0]["content"])
        self.assertIn("以创作者视角", first[0]["content"])
        self.assertEqual(second[0]["content"], chat.build_prompt([]))
        self.assertEqual(second[0], third[0])
        self.assertEqual([m["content"] for m in third[2::2]], answers[:2])
        for answer in answers:
            self.assertIn(answer, out.getvalue())

    @patch.object(chat, "dashscope")
    def test_user_memory_source(self, api):
        """保留每句原话的发言人，避免把模型的推测写成用户的记忆。"""
        answer = "你上次说的那件事，我没记清。"
        api.return_value = {"choices": [{"message": {"content": answer}}]}
        for source in ("user", "assistant"):
            with self.subTest(source=source):
                original = {"role": source, "content": "我想试试自己调参数"}
                history = [original.copy()]
                self.assertEqual(chat.reply(history, "那件事呢？", []), answer)
                messages = api.call_args.kwargs["messages"]
                self.assertEqual(messages[0]["content"], chat.build_prompt([]))
                self.assertEqual(messages[1], original)
                self.assertEqual(history[-1], {"role": "assistant", "content": answer})
