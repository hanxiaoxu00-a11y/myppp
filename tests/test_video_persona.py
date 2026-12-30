"""仅涉及视频精校稿和内存中的离线快照。"""
import unittest
from copy import deepcopy
from scripts import build_video_persona as video


class VideoPersonaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs, cls.chunks = video.prepare()

    def test_inventory(self):
        self.assertEqual(len(self.docs), 93)
        self.assertEqual(sum(d["chars"] for d in self.docs), 62155)
        self.assertEqual(sum(len(d["blocks"]) for d in self.docs), 138)
        self.assertEqual(sum(not d["original_date"] for d in self.docs), 1)
        self.assertEqual(sum(not d["title"] for d in self.docs), 2)
        self.assertTrue(all("/video/" in d["source_path"] for d in self.docs))

    def test_round_trip(self):
        video.verify(self.docs, self.chunks)
        for d in self.docs:
            items = [c for c in self.chunks if c["video_id"] == d["video_id"]]
            for i,c in enumerate(items):
                self.assertEqual((i,len(items)), (c["chunk_index"],c["chunk_count"]))
                self.assertTrue(c["time_start"] and c["time_end"])
                if c["overlap"]:
                    self.assertGreater(i,0)
                    self.assertEqual(items[i-1]["route"], c["route"])
                    self.assertEqual(items[i-1]["text"][-c["overlap"]:], c["text"][:c["overlap"]])

    def test_isolation(self):
        people = [c for c in self.chunks if c["persona_eligible"]]
        for c in people:
            self.assertFalse(c["attribution_verified"])
            self.assertTrue(set(video.DIMS).issubset(c["tags"]))
            for word in ("待核","星际猎手队长","银河系第一狙击手","不同生命短暂地放下身份",
                         "戴森","娇兰","安慕希","你通常不会主动跟人交谈","我本人姓王"):
                self.assertNotIn(word,c["text"])
        self.assertTrue(any("很有头脑的脸" in c["text"] for c in people))
        self.assertTrue(any("把我的OC和我本人当成两个独立的人" in c["text"] for c in people))
        self.assertTrue(any("不必急于" in c["text"] for c in people))
        self.assertTrue(any("星际猎手队长" in c["text"] and c["fictional"] for c in self.chunks))

    def test_review(self):
        reviews = [r for doc in self.docs for r in doc["ranges"] if "review" in r]
        self.assertEqual(len(reviews), 132)
        for r in reviews:
            self.assertIn(r["review"]["original"][1], video.LABELS)
            self.assertEqual(r["route"] == "persona", r["reference_use"] != "隔离")
        for c in self.chunks:
            if c["persona_eligible"]:
                self.assertIn(c["reference_use"], {"风格", "表达", "经历", "观点"})
                self.assertNotIn("物理防晒", c["text"])
                self.assertNotIn("炸醋汤", c["text"])
                if "很有头脑的脸" in c["text"]:
                    self.assertEqual(c["reference_use"], "风格")

    def test_reject_corruption(self):
        for field, value in (("text","改写"), ("video_id","错误"), ("persona_eligible",False)):
            bad = deepcopy(self.chunks[0])
            bad[field] = value
            with self.assertRaises(ValueError):
                video.verify(self.docs,[bad,*self.chunks[1:]])
        with self.assertRaises(ValueError):
            video.build_one(video.ROOT/self.docs[0]["source_path"], {"sha256":"变动"})


if __name__ == "__main__":
    unittest.main()
