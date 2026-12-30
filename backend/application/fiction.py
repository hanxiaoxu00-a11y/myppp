"""只为明确的星际猎手剧情问题查正文，按原帖区分 IF 和常规资料。"""
import json
import re
from functools import lru_cache
from backend.config import ROOT, SETTINGS
from backend.domain.catalog import FICTION

BRANCH = re.compile(r"(?<![a-z])if(?![a-z])|支线|大侵蚀|永夜第", re.I)
PLOT = re.compile(r"剧情|情节|故事|发生|关系|经历|原文|连载|结局|为什么|后来|怎么|第.{1,4}[章节]|番外|日记|小剧场")


def chapter(text):
    """统一 IF 微博标题、小红书章节号和用户提问的数字写法。"""
    key = re.sub(r"\s+", "", text).translate(str.maketrans("零一二三四五壹贰叁肆伍", "01234512345"))
    if "序章" in key:
        return "0"
    match = re.search(r"第([0-9]+)[章节]|IF线?[［（(【]?([0-9]+)", key, re.I)
    return (match[1] or match[2]) if match else None


def needs_story(text):
    """角色名单、普通称呼、本地身份问题无需向量化。"""
    return bool((PLOT.search(text) or BRANCH.search(text)) and not re.search("别剧透|不要剧透|不剧透|无剧透", text))


@lru_cache(maxsize=1)
def branches():
    """从首片取得分支，后续片继承原帖归属，排除其他创作。"""
    table = {}
    path = ROOT / "datasets" / SETTINGS["persona_snapshot"] / "fiction.jsonl"
    with path.open(encoding="utf8") as stream:
        for r in map(json.loads, stream):
            if r["chunk_index"] or r["label"] != "星际猎手":
                continue
            # 这三条同期短帖无明确分支，不作为任一分支的剧情证据。
            if r["doc_id"] in {"official_5349591131623257", "official_5369860969206961",
                               "official_5370278511120215"}:
                continue
            branch = bool(BRANCH.search(r["text"]))
            table[r.get("weibo_id") or r["note_id"]] = (
                "IF 支线" if branch else "常规资料", chapter(r["text"][:50]) if branch else None)
    return table


def passages(db, text, vector):
    """限定分支并按原帖去重，最多提供两段虚构证据。"""
    branch = "IF 支线" if BRANCH.search(text) else "常规资料"
    number = chapter(text) if branch == "IF 支线" else None
    ids = {key for key, (kind, index) in branches().items()
           if kind == branch and (number is None or index == number)}
    if not ids:
        return []
    rows = db.search(FICTION, data=vector, limit=12, filter="weibo_id in "+json.dumps(sorted(ids)),
                     output_fields=["weibo_id", "text", "source", "original_date", "metadata"],
                     search_params={"metric_type": "COSINE"})[0]
    hits = []
    for h in rows:
        row = h["entity"]
        uid = row["weibo_id"]
        if (uid not in ids or row["metadata"].get("label") != "星际猎手"
                or h["distance"] < SETTINGS["threshold"]):
            continue
        hits.append(dict(h, collection=FICTION, branch=branch))
        ids.remove(uid)
        if len(hits) == 2:
            break
    return hits
