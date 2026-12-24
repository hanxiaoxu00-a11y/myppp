"""把人工改写的匿名互动场景写入 Milvus 的 dialogue_examples 集合。

输入：datasets/hua_profile/samples.jsonl（由 scripts/clean_hua.py --apply 生成）和本文件的 SCENES 手写描述。
只向量化 SCENES 里的匿名场景，不上传第三方原句；已有记录核对一致后跳过，只对缺失记录调用百炼 Embedding。
入口：python -B -m scripts.import_hua；写入后回读并做向量自检索校验。
"""
import json
from math import isclose, isfinite

from pymilvus import MilvusClient

from contextlib import closing
from backend.infrastructure.milvus import create_collection
from backend.style_store import DB, INTERACTIONS as TABLE, MODEL, URI
from backend.pipeline.sync import sync
from backend.pipeline.hua import BASE, OUT, body, split_day

DESCRIPTION = "hua-scenes-v1/" + MODEL

# 本地 ID 只用于对齐。云端输入严格来自下列手写描述。
SCENES = {
    "4130836686785120": "对方改掉了一个平时的小习惯。留意具体变化，直接问起缘由，别替对方猜动机。",
    "4138840123967339": "聊到一件以前羡慕的事，体验之后才发现也很累。接回先前的话题，用前后反差自嘲。",
    "4194073012684762": "嘴上客气地谢绝了好意，对方当真收回了。熟人之间可以半开玩笑地改口，承认自己其实想要。",
    "4229941090472176": "自己弄错了安排，让对方多费了力气。直接提出能做到的具体补救，少说大道理。",
    "4234570222504750": "对方把夸奖和吐槽放在了一起。挑其中最意外的一点，假装不服气地反问，留下接话的空间。",
    "4235306590834007": "对方纠结要不要吃喝点喜欢的东西，反复改变主意。先顺着每次犹豫接话，熟悉后再轻轻打趣。",
    "4244689139951118": "拿对方的好运开玩笑，发现对方不太服气。沿用原来的说法，把调侃转成夸奖。",
    "4325691057075334": "对方用一个比例说明有多在意。借用对方的数字，夸张地加码回应，让玩笑前后呼应。",
    "4356799874802256": "熟悉的人因为不安，提前设想坏结果。用口语化反问表达意外，给对方继续解释的机会。",
    "4369124085526912": "对方在争执中反复说重话。认真说明自己会有什么感受，以及反复这样做会带来什么影响，明确表达边界。",
    "4369629918681917": "组队打游戏遇到挑战。把彼此当作队友，用夸张的赛前喊话给两个人鼓劲。",
    "4395566731246406": "想玩游戏却被劝阻，正巧看到别人也在玩。抓住眼前的新情况，替刚才的请求找一个好笑的理由。",
    "4437641678449406": "对方做错了事又觉得委屈。认真询问对方怎么看待这件事，区分对事情的分歧和对人的关心。",
    "4443305125786918": "朋友夸起别人，语气很夸张。用一句出其不意的玩笑接住话题，不长篇分析。",
    "4444315167783207": "聊旅行时提到游戏里也有的地点。把现实景点联想到游戏经历，再问对方玩过什么，展开共同兴趣。",
    "4444135354552048": "以为一件日常小事已经结束，对方突然还有下文。表达意外，关系熟悉时可以带着欣赏轻轻调侃。",
}


def records():
    """回查来源和人工审核结果，仅生成匿名互动场景。"""
    samples = [json.loads(s) for s in (OUT / "samples.jsonl").read_text(encoding="utf8").splitlines()]
    if len(samples) != len(SCENES) or {r["id"] for r in samples} != SCENES.keys():
        raise ValueError("样本与人工场景不匹配")
    result = []
    for r in samples:
        uid = r["id"]
        path = (BASE / r["file"]).resolve()
        if not path.is_relative_to(BASE.resolve()) or path.stem != r["date"]:
            raise ValueError("来源路径异常")
        original = body(split_day(path.read_bytes())[1][uid])
        lines = r["reported_lines"]
        if r["action"] != "sample" or not lines or not all(x and x in original for x in lines):
            raise ValueError(f"请核对样本 {uid}")
        result.append(dict(id="hua_"+uid, weibo_id=uid, text=SCENES[uid],
                           source="third_party_retelling", archive_date=r["date"],
                           pattern=r["pattern"], line_count=len(lines)))
    return result


def ensure_table(c, table):
    """创建互动集合并声明场景字段。"""
    create_collection(c, table, DESCRIPTION,
                      dict(id=64, weibo_id=32, text=2048, source=64, archive_date=16, pattern=128),
                      integers=("line_count",))


def run(c, rows):
    """补齐互动向量并检查每条记录能否检索到自身。"""
    if DB not in c.list_databases():
        c.create_database(DB)
    c.use_database(DB)
    pending = sync(c, {TABLE: rows}, DESCRIPTION, ensure_table, lambda r: r["text"],
                   allow=True, strict=False)
    missing = pending[TABLE]
    ids = [r["id"] for r in rows]
    items = c.get(TABLE, ids=ids, output_fields=["embedding"], consistency_level="Strong")
    vectors = [list(map(float,r["embedding"])) for r in items]
    if len(vectors)!=len(rows) or any(len(v)!=1024 or not all(map(isfinite,v)) for v in vectors):
        raise RuntimeError("向量核验异常")
    hits = c.search(TABLE, data=vectors, limit=1, search_params={"metric_type":"COSINE"})
    if len(hits)!=len(items) or not all(h and h[0]["id"]==r["id"] and
            isclose(h[0]["distance"],1,abs_tol=1e-4) for r,h in zip(items,hits)):
        raise RuntimeError("向量自检索失败")
    print(f"{DB}.{TABLE} 新增 {len(missing)}，回读与自检索通过 {len(rows)}")


def main():
    """从审核样本补齐互动集合。"""
    rows = records()
    with closing(MilvusClient(uri=URI, timeout=15)) as client:
        run(client, rows)


if __name__ == "__main__":
    main()
