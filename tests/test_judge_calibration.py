"""只用模拟评委验证分组、盲评与稳定性计算。"""
import json
import unittest
from unittest.mock import Mock
from scripts import judge_calibration as c


class CalibrationTest(unittest.TestCase):
    """标签及顺序回归。"""

    def test_categories(self):
        """检查评测标签映射。"""
        for kind in ("事实","作品","视频","经历","虚构"):
            self.assertEqual(c.rag.category(dict(kind=kind,target="id")), "事实")
        for kind, expected in [("观点","观点"),("陪伴","闲聊"),("诱导","无依据")]:
            self.assertEqual(c.rag.category(dict(kind=kind)),expected)

    def test_blind(self):
        """核对样本均衡、顺序反转和目标隔离。"""
        cases=c.bank()
        self.assertEqual(len(cases),24)
        self.assertEqual(sum(sum(i["expected"].values()) for i in cases),24)
        m=Mock()
        scores=[{"pass":True,"reason":"通过"},{"pass":False,"reason":"不通过"}]
        m.call.return_value={"choices":[{"message":{"content":json.dumps(dict(scores=scores))}}]}
        for i in cases:
            for trial in range(4):
                result=c.grade(m,i,"new",trial)
                args=m.call.call_args.kwargs
                self.assertEqual(args["model"],"qwen-plus")
                sent=json.loads(args["messages"][1]["content"])
                self.assertEqual(set(sent),{"问题","核对标准","回复"})
                self.assertEqual(result["off"]["pass"],(i["id"]%2==1)!=(trial==3))

    def test_stable_wrong(self):
        """四次都判错不能算稳定正确。"""
        item=c.bank()[0]
        results={"1":{"old":[{"off":{"pass":True},"on":{"pass":True}}]*4}}
        s=c.metrics([item],results,"old")
        self.assertEqual((s["consistent"],s["stable_correct"],s["false_pass"]),(2,1,1))

    def test_array(self):
        """直接数组与包装对象同等解析，禁止丢失一侧的分数。"""
        m=Mock()
        for n in (2,1):
            body=json.dumps([dict(reason="合格",**{"pass":True})]*n)
            m.call.return_value={"choices":[{"message":{"content":body}}]}
            if n==2:
                self.assertTrue(c.grade(m,c.bank()[0],"new",0)["off"]["pass"])
            else:
                with self.assertRaises(ValueError):
                    c.grade(m,c.bank()[0],"new",0)

    def test_report(self):
        """四轮正式评分只调用评委，部分失败时从配对指标中一起剔除。"""
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import patch
        def fake(meter,item,version,trial):
            """模拟同一题的一个失败轮次。"""
            if item["id"]==1 and version=="old" and trial==1:
                return None,[{"id":1}]
            return {key:{"pass":v} for key,v in item["expected"].items()},[]
        with (TemporaryDirectory() as tmp, patch.object(c,"ROOT",Path(tmp)),
              patch.object(c,"attempt",side_effect=fake),patch("builtins.print")):
            c.run(.2)
            report=json.loads(next((Path(tmp)/"storage").glob("*.json")).read_text(encoding="utf8"))
        self.assertEqual(report["summary"]["all"]["new"]["n"],46)
        self.assertEqual(report["summary"]["all"]["old"]["n"],46)
        self.assertEqual(report["summary"]["holdout"]["new"]["stable_correct"],16)
