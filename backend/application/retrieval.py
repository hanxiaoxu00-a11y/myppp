"""协调本地角色、作品和微博检索，按来源阈值筛选和去重。"""
from backend import works
from backend.domain.ranking import eligible, deduplicate
from backend.config import SETTINGS
from backend.ports import Embed, Search
from backend.domain.catalog import TABLE, INTERACTIONS, KNOWLEDGE, MEMES, OC
from backend.application.characters import character_hits, OC_IDS, OC_FILTER

THRESHOLD = SETTINGS["threshold"]
BACKGROUND_THRESHOLD = SETTINGS["background_threshold"]

def retrieve(c: Search, text, include_works=False, cards=(), *, embed: Embed):
    """优先使用本地角色资料和作品证据，其次检索微博并按原帖去重。"""
    characters = character_hits(text)
    if characters:
        return characters
    vector = embed([text])
    hits = works.search(c, text, vector[0], cards) if include_works else []
    if any(selected(h) for h in hits):
        # 命中作品时只提供当前问题的证据，避免微博风格样例抢占事实。
        return hits
    background = ["source", "original_date", "text", "terms", "weibo_id"]
    for table, limit, fields in (
        (TABLE, 3, ["source", "original_date", "text", "weibo_id"]),
        (INTERACTIONS, 1, ["pattern", "text"]),
        (KNOWLEDGE, 4, background),
        (MEMES, 100, background),
    ):
        found = c.search(table, data=vector, limit=limit, output_fields=fields,
                         filter="" if table == INTERACTIONS else OC_FILTER,
                         search_params={"metric_type":"COSINE"})[0]
        for h in found:
            if h["entity"].get("weibo_id") in OC_IDS:
                continue
            if table == MEMES and not any(t in text for t in h["entity"]["terms"].split()):
                continue
            hits.append(dict(h, collection=table))
            if table == MEMES:
                break
    return deduplicate(hits, selected)


def selected(h):
    """统一应用集合阈值和角色旧帖排除表。"""
    return eligible(h, OC_IDS, THRESHOLD, BACKGROUND_THRESHOLD)
