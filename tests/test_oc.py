"""test_oc：虚构角色检索的单元测试。

覆盖：七个《星际猎手》角色的名单与别名命中、“铃兰怎么养”等普通词不误触角色、
角色检索不调用 Embedding、旧帖 ID 被过滤且不进入提示词。
"""
import unittest
from unittest.mock import Mock, patch

from scripts import chat


class CharacterTest(unittest.TestCase):
    """虚构角色检索。"""
    @patch.object(chat, "embed")
    def test_roster_and_aliases(self, embed):
        """验证角色名单和别名。"""
        roster = chat.retrieve(None, "星际猎手的七个角色是谁")
        self.assertEqual(len({h["entity"]["name"] for h in roster}), 7)
        for text, name in [("铃兰是谁", "铃弗瑞迪尔"), ("阿谶", "谶"),
                           ("麦伦大侠", "斯沃德·麦伦"), ("鱼大王", "塔拉撒里昂")]:
            hits = chat.retrieve(None, text)
            stories = {h["entity"]["name"] for h in hits if h["entity"]["kind"] == "故事"}
            self.assertEqual(stories, {name})
            self.assertIn("虚构设定", chat.build_prompt(hits))
        embed.assert_not_called()

    def test_ordinary(self):
        """验证普通词不误触。"""
        for text in ("铃兰花怎么养", "一语成谶", "今天的天气", "铃兰的花语", "另外一本书的七个角色"):
            self.assertEqual(chat.character_hits(text), [])

    @patch.object(chat, "embed")
    def test_block_old_rows(self, embed):
        """验证角色旧帖隔离。"""
        c = Mock()
        row = dict(weibo_id="5299607857006784", text="后厨小剧场")
        hit = dict(distance=1, entity=row)
        c.search.side_effect = [[[hit]], [[]], [[hit]], [[hit]]]
        self.assertEqual(chat.retrieve(c, "泡面"), [])
        self.assertNotIn(row["text"], chat.build_prompt([dict(hit, collection=chat.KNOWLEDGE)]))
        self.assertNotIn("铃弗瑞迪尔", chat.build_prompt([]))
        embed.assert_called_once()
