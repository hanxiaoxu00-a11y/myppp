"""test_knowledge：scripts/build_knowledge.py 的单元测试。

覆盖：知识切片每片不超过 420 字且拼接可还原原文；私信、手机号、微博版式噪声和链接会被过滤。
"""
import unittest
from scripts.build_knowledge import chunks, approve


class KnowledgeTest(unittest.TestCase):
    """知识审核。"""
    def test_split(self):
        """验证切片可还原且不超长。"""
        for t in ("甲"*420, "乙"*1000, "句子。"*300):
            pieces = list(chunks(t))
            self.assertEqual("".join(pieces), t)
            self.assertTrue(all(0 < len(p) <= 420 for p in pieces))

    def test_filter(self):
        """验证排除隐私与版式噪声。"""
        for text in ("私信内容", "手机号123456", "微博正文", "https://example.org"):
            self.assertFalse(approve(dict(category="extended", raw_text=text,
                                          clean_text=text, weibo_id="1"))[0])
