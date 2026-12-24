"""test_dataset：scripts/build_dataset.py 的单元测试。

覆盖：日存档解析与标题/ID 校验、记忆盒子正文的日期提取、不猜测缺失日期、整理内容过滤、
精确重复与同日近似重复的判定。用 runpy 直接加载脚本，不读取原始存档。
"""
import runpy
import unittest
from pathlib import Path

app = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/build_dataset.py"))


def record(text, uid="1"):
    """生成不读取真实存档的测试样本。"""
    return {"id": uid, "source": "memory_box", "archive_time": "2024-06-01T21:00:00",
            "raw_text": text}


class DatasetTests(unittest.TestCase):
    """语料处理。"""
    def test_day(self):
        """验证日存档格式与编号。"""
        md = "## 2024-01-01 [蒲熠星] 微博存档\n"
        for uid in (1, 2):
            md += f"### 00:01:02\n<!-- weibo_id: {uid} -->\n哈哈哈\n啊？[doge]\n![img](a.jpg)\n---\n"
        rows = list(app["parse_day"](md, "2024-01-01", "official"))
        self.assertEqual(len(rows), 2)
        app["prepare"](rows[0])
        self.assertEqual(rows[0]["clean_text"], "哈哈哈\n啊？[doge]")
        self.assertTrue(rows[0]["has_image"])
        with self.assertRaises(ValueError):
            list(app["parse_day"](md.replace("weibo_id", "missing"), "2024-01-01", "official"))

    def test_caption(self):
        """验证标注时间解析。"""
        r = record("2023-11-30 12:\xa013\n这次解题主打的就是一个悠闲#超机智青年大会#")
        app["prepare"](r)
        self.assertEqual(r["original_time"], "2023-11-30T12:13:00")
        self.assertEqual(r["clean_text"], "这次解题主打的就是一个悠闲")
        self.assertEqual(r["topics"], ["超机智青年大会"])

    def test_no_guess(self):
        """验证不推测缺失日期。"""
        for text in ["29-12-01 12:01 你好", "2023-02-29 12:00 你好", "没有日期"]:
            r = record(text)
            self.assertEqual(app["prepare"](r)[0], "review")
            self.assertIsNone(r["original_date"])

    def test_filter(self):
        """验证过滤整理说明。"""
        for text in ["2019*08*06微博互动", "来自私信", "他昨天赞过的微博", "分享视频"]:
            self.assertEqual(app["prepare"](record(text))[0], "excluded")
        r = record("23.12.01 12:00 哈哈哈//@别人:引用内容")
        self.assertEqual(app["prepare"](r)[0], "review")
        self.assertEqual(r["clean_text"], "哈哈哈")

    def test_duplicates(self):
        """验证精确去重和相似审核。"""
        rows = [record("23-12-01 12:00 " + text, str(i)) for i, text in enumerate(
            ["今天的天空为什么这么蓝呀？", "今天的天空 为什么这么蓝呀？", "今天的天空为什么这么蓝啊？"])]
        groups = app["classify"](rows)
        self.assertEqual(groups["duplicates"][0]["duplicate_of"], "0")
        self.assertEqual(groups["review"][0]["similar_to"], "0")
