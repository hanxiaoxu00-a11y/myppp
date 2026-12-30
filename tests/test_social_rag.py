"""新版社交资料检索和隔离的离线回归。"""
import unittest
from unittest.mock import Mock, patch

from backend.application import prompts, retrieval, fiction
from backend.application.chat import turn
from backend.application.characters import PU, TATA
from backend.domain.catalog import FICTION, INTERACTIONS, KNOWLEDGE, TABLE
from backend.pipeline.social import prepare


class SocialTests(unittest.TestCase):
    """用本地快照和模拟向量客户端检查路由。"""

    def test_snapshot(self):
        """确保虚构、宣传和未核实内容不能进入日常库。"""
        groups, _ = prepare()
        self.assertTrue(all(r["persona_eligible"] for k in (TABLE, KNOWLEDGE) for r in groups[k]))
        self.assertFalse(any(r["persona_eligible"] for r in groups[FICTION]))
        self.assertEqual({r["source"] for r in groups[KNOWLEDGE]}, {"official", "xhs", "xhs_video"})

    def test_support(self):
        """情绪陪伴不引入事实和作品，复用一次向量请求。"""
        db, embed = Mock(), Mock(return_value=[[1]])
        db.search.return_value = [[]]
        retrieval.retrieve(db, "今天好累啊，不想上班", True, embed=embed)
        self.assertEqual([x.args[0] for x in db.search.call_args_list], [TABLE, INTERACTIONS])
        embed.assert_called_once()

    def test_ranking(self):
        """观点优先，但不得提升未过门槛的记录。"""
        db = Mock()
        rows = [dict(distance=score, entity=dict(weibo_id=str(i), metadata=dict(categories=[category])))
                for i, (score, category) in enumerate([(.68, "个人经历"), (.66, "思想观点"), (.59, "思想观点")])]
        db.search.side_effect = [[rows], [[]], [[]]]
        hits = retrieval.retrieve(db, "你觉得人生有什么意义", embed=Mock(return_value=[[1]]))
        self.assertEqual([h["entity"]["weibo_id"] for h in hits if retrieval.selected(h)], ["1", "0"])

    def test_story(self):
        """真实对话入口只召回指定支线章节，保留作者视角。"""
        keys = fiction.branches()
        fifth = next(k for k, v in keys.items() if v == ("IF 支线", "5"))
        other = next(k for k, v in keys.items() if v == ("IF 支线", "4"))
        db = Mock()
        db.search.return_value = [[dict(distance=.8, entity=dict(weibo_id=k, text=t,
                                    metadata=dict(label="星际猎手"))) for k, t in
                                   [(other, "错误章节"), (fifth, "正确章节")]]]
        search = lambda q, **kw: retrieval.retrieve(db, q, embed=Mock(return_value=[[1]]), **kw)
        _, hits = turn(Mock(), PU, "星际猎手IF第五章发生了什么", True, search, Mock())
        self.assertEqual(db.search.call_args.args[0], FICTION)
        db.search.assert_called_once()
        with patch.object(prompts, "address_context", return_value=""):
            prompt = prompts.build_prompt(hits)
            self.assertIn("正确章节", prompt)
            self.assertNotIn("错误章节", prompt)
            self.assertNotIn("正确章节", prompts.build_prompt(hits, TATA))

    def test_local(self):
        """基础身份与禁止剧透的问题只查本地设定。"""
        embed = Mock()
        for q in ("烬行是谁", "星际猎手的剧情不要剧透"):
            self.assertTrue(retrieval.retrieve(None, q, embed=embed))
        embed.assert_not_called()

    def test_video_manifest(self):
        """复审视频按用途唯一分流，模拟严格复查与重复导入均不写入。"""
        from backend.pipeline.sync import sync
        groups, desc = prepare()
        video = {k: [r for r in rows if r["source"] == "xhs_video"] for k, rows in groups.items()}
        self.assertEqual({k: len(v) for k, v in video.items() if v}, {TABLE: 22, KNOWLEDGE: 84})
        self.assertEqual(len({r["id"] for rows in video.values() for r in rows}), 106)
        for key, rows in video.items():
            for r in rows:
                self.assertEqual(r["metadata"]["reference_use"] == "风格", key == TABLE)
                self.assertEqual(r["weibo_id"], r["metadata"]["note_id"])
                self.assertFalse(r["metadata"]["attribution_verified"])
        db = Mock()
        db.describe_collection.return_value = {"description": desc}
        records = {k: {r["id"]: r for r in v} for k, v in groups.items()}
        db.query.side_effect = lambda k, **kw: [{"count(*)": len(records[k])}]
        db.get.side_effect = lambda k, ids, **kw: [dict(records[k][i], embedding=[1.0]*1024) for i in ids]
        with patch("backend.pipeline.sync.embed") as embed, patch("builtins.print"):
            for verify in (True, False):
                result = sync(db, groups, desc, Mock(), lambda r: r["text"], allow=not verify, verify_only=verify)
                self.assertFalse(any(result.values()))
            embed.assert_not_called()
            db.insert.assert_not_called()

    def test_video_prompt(self):
        """视频知识与风格分别标明未核声，同帖只采纳一次。"""
        from backend.domain.catalog import VIDEO_LABEL
        from backend.domain.ranking import deduplicate
        hits = [dict(collection=k, distance=.99, entity=dict(source="xhs_video", original_date="",
                weibo_id="1", text=text)) for k, text in [(TABLE, "口语样本"), (KNOWLEDGE, "背景片段")]]
        with patch.object(prompts, "address_context", return_value=""):
            for hit in hits:
                prompt = prompts.build_prompt([hit])
                self.assertIn(VIDEO_LABEL, prompt)
                self.assertNotIn("粉丝整理，归属待核实", prompt)
            prompt = prompts.build_prompt(deduplicate(hits, retrieval.selected))
            self.assertIn("背景片段", prompt)
            self.assertNotIn("口语样本", prompt)

    def test_video_refs(self):
        """聊天来源显示视频归属与未核声状态。"""
        import io
        from scripts import chat
        from backend.domain.catalog import VIDEO_LABEL
        hit = dict(collection=TABLE, id="clip", distance=.99,
                   entity=dict(source="xhs_video", original_date="", text="口语样本"))
        with (patch.object(chat, "client"), patch.object(chat, "retrieve", return_value=[hit]),
              patch.object(chat, "reply", return_value="你好"), patch("sys.stdout", new_callable=io.StringIO) as out,
              patch("sys.argv", ["chat", "--ask", "怎么了", "/refs"])):
            chat.main()
        self.assertIn(VIDEO_LABEL, out.getvalue())
        self.assertIn("日期待核", out.getvalue())

    def test_multi_source_event(self):
        """档案先命中仍查知识，关键词覆盖能逆转小幅分差，不能绕过阈值。"""
        from backend.domain.catalog import PROFILE
        query = "回母校参加校园活动时和哪个社团的学弟跳舞？"
        profile = dict(collection=PROFILE, rank=.68, distance=.68, skip=False,
                       entity=dict(title="另一场活动", text="参加过舞蹈节目"))
        db, embed = Mock(), Mock(return_value=[[1]])
        db.search.return_value = [[
            dict(distance=.66, entity=dict(text="回母校参加校园活动，和社团的学弟跳舞", weibo_id="1")),
            dict(distance=.59, entity=dict(text=query, weibo_id="2")),
            dict(distance=.64, entity=dict(text="回母校参加校园活动", weibo_id="1"))]]
        with patch.object(retrieval.works, "search", return_value=[profile]):
            hits = retrieval.retrieve(db, query, True, embed=embed)
        embed.assert_called_once_with([query])
        self.assertEqual(db.search.call_args.args[0], KNOWLEDGE)
        used = [h for h in hits if retrieval.selected(h)]
        self.assertEqual(used[0]["collection"], KNOWLEDGE)
        self.assertEqual([h["entity"]["weibo_id"] for h in used if h["collection"] == KNOWLEDGE], ["1"])

    def test_role_scope(self):
        """现实制作不返回身份卡，短名依靠档案上下文排歧。"""
        from backend.application.characters import character_hits
        self.assertFalse(character_hits("你经历的OC巡演舞台设计有什么难点？"))
        self.assertFalse(character_hits("一语成谶，仿古剑坏了"))
        self.assertTrue(character_hits("OC里队长是谁？"))
        self.assertTrue(any("剑魂" in h["entity"]["text"] for h in character_hits("谶网购仿古剑以后呢？")))

    def test_first_party(self):
        """本人观点保护原帖，但不可突破最低采纳门槛。"""
        from backend.domain.ranking import rank_facts
        from backend.domain.catalog import MUSIC
        song = dict(collection=MUSIC, rank=1.1, distance=.92, skip=False, entity={"title":"题名"})
        def post(score):
            """生成相关的本人原帖。"""
            return dict(collection=KNOWLEDGE, distance=score, entity=dict(text="故乡", source="official",
                        metadata={"attribution_verified":True}))
        hits = rank_facts("怎么理解故乡", [song, post(.72), post(.4)], retrieval.selected, prefer_original=True)
        self.assertEqual(hits[0]["priority"], "观点原帖")
        self.assertEqual(sum(map(retrieval.selected,hits)),2)
