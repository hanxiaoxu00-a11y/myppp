"""十题试跑离线验证，不使用任何密钥或真实用户信息。"""
import json
import unittest
from unittest.mock import Mock, patch

from scripts import evaluate_rag as pilot


class PilotTest(unittest.TestCase):
    """模拟模型、向量和只读搜索。"""

    def test_pipeline(self):
        """跑完十组对照，核对实际请求、盲评及计量。"""
        def fake(endpoint, **kw):
            """以固定答案验证盲评顺序还原。"""
            usage = dict(prompt_tokens=100, completion_tokens=10)
            if endpoint == "embeddings":
                return dict(data=[dict(index=0, embedding=[1.0]*1024)], usage=dict(total_tokens=20))
            if kw["model"] == "qwen-plus":
                data = json.loads(kw["messages"][1]["content"])
                self.assertEqual(set(data), {"问题","核对标准","回复"})
                text = json.dumps({"scores":[{"pass": v == "乙", "reason":"模拟"} for v in data["回复"]]})
            else:
                text = next(responses)
            return dict(choices=[dict(message=dict(content=text))], usage=usage)

        responses = iter(["甲","乙"]*10)
        db = Mock(spec=["search"])
        db.search.return_value = [[]]
        meter = pilot.Meter(2)
        with (patch.object(pilot.ai, "request", side_effect=fake),
              patch.object(pilot.user_profile, "current", return_value={}),
              patch.object(pilot.style_store, "dashscope", meter.call)):
            rows = [pilot.evaluate(db, meter, case, "deepseek-flash") for case in pilot.CASES]
        summary = pilot.summarize(rows)
        self.assertEqual(summary["passed"], {"on":10, "off":0})
        self.assertEqual(summary["anchored"], 6)
        self.assertEqual(summary["target_in_prompt"], 1)
        self.assertEqual(sum(c["model"]=="deepseek-flash" for c in meter.calls), 20)
        self.assertEqual(sum(c["model"]=="qwen-plus" for c in meter.calls), 10)

    def test_budget(self):
        """预算不足时不发出请求。"""
        with patch.object(pilot.ai, "request") as api, self.assertRaises(RuntimeError):
            pilot.Meter(.00001).call("embeddings", model="text-embedding-v4", input=["测试"])
        api.assert_not_called()

    def test_rejudge(self):
        """保证旧评语不泄露、不改旧答案，按上次展示顺序还原结果。"""
        row = dict(question="问题", rubric="标准", answers={"off":"甲","on":"乙"},
                   scores={"on":{"pass":False,"reason":"旧理由"}, "off":{"pass":True}})
        meter = Mock()
        raw = {"scores":[{"pass":True,"reason":"询问"},{"pass":False,"reason":"错误断言"}]}
        meter.call.return_value = {"choices":[{"message":{"content":json.dumps(raw)}}]}
        new = pilot.judge(meter, row, list(row["scores"]))
        sent = json.loads(meter.call.call_args.kwargs["messages"][1]["content"])
        self.assertEqual(sent, {"问题":"问题","核对标准":"标准","回复":["乙","甲"]})
        self.assertTrue(new["scores"]["on"]["pass"])
        self.assertFalse(row["scores"]["on"]["pass"])
        self.assertEqual(row["answers"], new["answers"])

    def test_frozen_bank(self):
        """题库分层且不复用试跑题干或指定资料。"""
        from collections import Counter
        bank = pilot.suite()
        self.assertEqual([i["id"] for i in bank], list(range(1,101)))
        self.assertEqual(len({i["case"][1] for i in bank}), 100)
        counts = Counter(i["case"][0] for i in bank)
        held = Counter(i["case"][0] for i in bank if i["split"]=="holdout")
        self.assertEqual(len(counts), 8)
        self.assertEqual(held, {k:v//5 for k,v in counts.items()})
        refs = [i["case"][3] for i in bank if i["case"][3]]
        self.assertEqual(len(set(refs)), 60)
        self.assertFalse(set(refs) & {c[3] for c in pilot.CASES})
        self.assertFalse({i["case"][1] for i in bank} & {c[1] for c in pilot.CASES})

    def test_suite_resume(self):
        """中断后沿用部分费用，续跑跳过已完成题，留出题最后运行。"""
        from pathlib import Path
        from tempfile import TemporaryDirectory
        cases = [{"id":1, "split":"holdout", "case":"甲"}, {"id":2, "split":"dev", "case":"乙"}]
        done = dict(target=None, scores={"on":{"pass":True},"off":{"pass":False}})
        def simulate(db, meter, case, model):
            """模拟部分请求成功后发生中断。"""
            meter.calls.append({"yuan":.1})
            if case=="甲":
                raise RuntimeError("中断")
            return done
        with (TemporaryDirectory() as folder, patch.object(pilot,"ROOT",Path(folder)),
              patch.object(pilot,"suite",return_value=cases), patch.object(pilot.style_store,"client"),
              patch("builtins.print")):
            with patch.object(pilot,"evaluate",side_effect=simulate), self.assertRaises(RuntimeError):
                pilot.run_suite(pilot.Meter(1),"deepseek-flash")
            path = next((Path(folder)/"storage").glob("rag100-*.json"))
            with patch.object(pilot,"evaluate",return_value=done) as call:
                pilot.run_suite(pilot.Meter(1),"deepseek-flash",path.name)
                call.assert_called_once()
                self.assertEqual(call.call_args.args[2],"甲")
            result = json.loads(path.read_text(encoding="utf8"))
            self.assertEqual(result["yuan"],.2)
            self.assertEqual([r["id"] for r in result["rows"]],[2,1])
            self.assertEqual(result["splits"]["holdout"]["completed"],1)

    def test_extra_holdout(self):
        """独立集不复用试跑和百题的原题或锚点。"""
        prior = list(pilot.CASES) + [item["case"] for item in pilot.suite()]
        extra = pilot.extra_suite()
        self.assertEqual(len(extra), 20)
        self.assertEqual(len({r["case"][1] for r in extra}), 20)
        self.assertFalse({r["case"][1] for r in extra} & {c[1] for c in prior})
        self.assertFalse({r["case"][3] for r in extra if r["case"][3]} & {c[3] for c in prior})

    def test_replay_extended(self):
        """重评沿用原来盲评次序，不启用检索和聊天，独立集单独统计。"""
        from pathlib import Path
        from tempfile import TemporaryDirectory
        cases = pilot.suite()+pilot.extra_suite()
        rows = []
        for item in cases:
            k,q,r,t=item["case"]
            rows.append(dict(id=item["id"],kind=k,question=q,rubric=r,target=t,split=item["split"],
                             answers={"on":"甲","off":"乙"},scores={"on":{}, "off":{}}, evidence=[]))
        def fake(meter,row,order):
            """模拟新版判分并验证顺序。"""
            self.assertEqual(order, ["on","off"])
            return dict(row,scores={"on":{"pass":True},"off":{"pass":False}})
        with (TemporaryDirectory() as temp, patch("builtins.print"), patch.object(pilot,"judge",side_effect=fake),
              patch.object(pilot.style_store,"client",side_effect=AssertionError),
              patch.object(pilot,"evaluate",side_effect=AssertionError)):
            path=Path(temp)/"rag100-demo.json"
            data=json.dumps(dict(rows=rows,judge="qwen-plus",model="demo",summary={},splits={"new_holdout":{}}))
            path.write_text(data,encoding="utf8")
            pilot.replay(path,pilot.Meter(1))
            self.assertEqual(path.read_text(encoding="utf8"),data)
            report=json.loads(next(Path(temp).glob("rag-rescore*.json")).read_text(encoding="utf8"))
            self.assertEqual(report["summary"]["passed"]["on"],100)
            self.assertEqual(report["splits"]["new_holdout"]["completed"],20)
