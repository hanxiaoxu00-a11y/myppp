"""用固定问题验证作品检索，输出命中率和误召回，默认不调用付费接口。"""
from backend import works as w
from contextlib import closing
from backend.style_store import client, embed
from backend.pipeline.sync import parts
from backend.application.intent import profile_matches
from backend.application.retrieval import selected
from backend.application.prompts import build_prompt
import argparse

CASES = [
    ("the way to die", w.MUSIC, "A Way To Die"),
    ("宇宙情歌是谁作词的", w.MUSIC, "宇宙情歌"),
    ("哪首歌里有草莓朗姆", w.MUSIC, "宇宙情歌"),
    ("把小说家改成lovelist的歌叫什么", w.MUSIC, "幻想对白"),
    ("当时为什么讨厌自己的名字", w.PROFILE, "狐狸精"),
    ("你本科读的什么专业", w.PROFILE, "求学"),
    ("为什么人会害怕做选择", w.PROFILE, "选择"),
    ("有人自林中坠落的封面有什么设计", w.BOOKS, w.BOOK),
    ("读者怎么看《有人自林中坠落》", w.BOOKS, w.BOOK),
    ("萨特的杯子和小说有什么共同母题", w.PHIL, "自由意志"),
    ("怎么理解存在主义", w.PHIL, "存在主义"),
    ("哪个角色会自己发电抵电费", w.OC, "赛博恩"),
    ("那个收藏泥爪印箭袋的角色是谁", w.OC, "烬行"),
    ("今天晚饭吃什么", None, None),
    ("你觉得这花香不香", None, None),
    ("今天过得一般般", None, None),
    ("我家猫猫的照片", None, None),
    ("我好想睡觉", None, None),
    ("哪首歌的制作名单有天文学顾问", w.MUSIC, "宇宙情歌"),
    ("你学生时代为什么被叫做狐狸精", w.PROFILE, "狐狸精"),
    ("你当年辞职以后就不迷茫了吗", w.PHIL, "自由意志"),
    ("我刚买了一杯奶茶", None, None),
]

REQUIRED = {
    "宇宙情歌是谁作词的":"song_04", "哪首歌里有草莓朗姆":"song_04_wb",
    "有人自林中坠落的封面有什么设计":"作者谈创作_2",
    "读者怎么看《有人自林中坠落》":"读者怎么说_0",
    "萨特的杯子和小说有什么共同母题":"自由意志_0",
    "哪个角色会自己发电抵电费":"oc_赛博恩_3",
    "那个收藏泥爪印箭袋的角色是谁":"oc_烬行_3",
}


def main():
    """用固定问题验证作品检索，输出命中率和误召回，默认不调用付费接口。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    ok = 0
    with closing(client()) as c:
        for batch in parts(CASES,10):
            vectors = embed([q for q,_,_ in batch])
            for (q,t,title),vec in zip(batch,vectors):
                hits = w.search(c,q,vec,profile_matches(q))
                adopted = [(h["collection"],h["entity"]["title"]) for h in hits if selected(h)]
                passed = (t,title) in adopted if t else not adopted
                if q in REQUIRED:
                    passed &= any(selected(h) and h["id"]==REQUIRED[q] for h in hits)
                prompt = build_prompt(hits)
                passed &= all((h["entity"]["text"] in prompt)==selected(h) for h in hits)
                ok += passed
                print("OK" if passed else "FAIL",q,[(h["entity"]["title"],round(h["distance"],2),h["entity"]["id"],h["skip"]) for h in hits[:3]],flush=True)
        print("通过",ok,"/",len(CASES))
        if ok!=len(CASES):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
