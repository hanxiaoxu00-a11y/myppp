"""协调本地角色、作品和微博检索，按来源阈值筛选和去重。"""
import re
from backend import works
from backend.application.fiction import needs_story, passages
from backend.domain.ranking import eligible, deduplicate, rank_facts
from backend.config import SETTINGS
from backend.ports import Embed, Search
from backend.domain.catalog import TABLE, INTERACTIONS, KNOWLEDGE, MEMES, FICTION
from backend.application.characters import character_hits, OC_IDS, OC_FILTER, production_question

THRESHOLD = SETTINGS["threshold"]
BACKGROUND_THRESHOLD = SETTINGS["background_threshold"]


def intent(text):
    """只决定检索资料的优先级，不决定如何回复。"""
    if re.search("怎么理解|如何理解|你当时的想法|你觉得|你怎么看|你认为|人生|价值观|意义|哲学|创作初衷|为什么写", text):
        return "观点"
    if re.search("瓜蛋|瓜裟|瓜鸹乐|你小时候|你以前|你的经历|哪一年|哪所|什么时候|你养", text):
        return "经历"
    if re.search("好累|累了|烦死|焦虑|难过|不开心|失眠|好怕|不想上班|想哭|安慰|抱抱|委屈|心情不好", text):
        return "陪伴"
    if re.search("想你|晚安|早安|臭屁|哈哈|逗我|开玩笑|好想你|陪我|喜欢你", text):
        return "互动"
    return "通用"


def preference(hit, mode):
    """同等相似度附近优先符合意图的标签，不修改原始分数或放宽门槛。"""
    meta = hit["entity"].get("metadata", {})
    tags = meta.get("tags", {})
    if mode == "陪伴":
        return "鼓励" in tags.get("interaction", []) or "祝福" in tags.get("interaction", [])
    if mode == "互动":
        return meta.get("label") == "调侃" or "互动表达" in meta.get("categories", [])
    if mode == "观点":
        return "思想观点" in meta.get("categories", [])
    return mode == "经历" and "个人经历" in meta.get("categories", [])

def retrieve(c: Search, text, include_works=False, *, embed: Embed):
    """优先使用本地角色资料和作品证据，其次检索微博并按原帖去重。"""
    characters = character_hits(text)
    if characters:
        if needs_story(text):
            return characters + passages(c, text, embed([text]))
        return characters
    mode = "经历" if production_question(text) else intent(text)
    social = mode in ("陪伴", "互动") and not (include_works and works.titles(text))
    vector = embed([text])
    hits = works.search(c, text, vector[0]) if include_works and not social else []
    merge = any(selected(h) for h in hits)
    if merge:
        # 作品或档案有候选时，仍检查同一问题在社交知识库里的证据。
        tables = (KNOWLEDGE,)
    elif social:
        tables = (TABLE, INTERACTIONS)
    elif mode in ("经历", "观点"):
        tables = (KNOWLEDGE, MEMES, TABLE)
    else:
        tables = (TABLE, INTERACTIONS, KNOWLEDGE, MEMES)
    background = ["source", "original_date", "text", "terms", "weibo_id"]
    specs = {TABLE: (3, ["source", "original_date", "text", "weibo_id", "metadata"]),
             INTERACTIONS: (1, ["pattern", "text"]), KNOWLEDGE: (4, background+["metadata"]),
             MEMES: (100, background)}
    for table in tables:
        limit, fields = specs[table]
        rerank = mode != "通用" and table in (TABLE, KNOWLEDGE)
        found = c.search(table, data=vector, limit=12 if rerank else limit, output_fields=fields,
                         filter="" if table == INTERACTIONS else OC_FILTER,
                         search_params={"metric_type":"COSINE"})[0]
        candidates = []
        for h in found:
            if h["entity"].get("weibo_id") in OC_IDS:
                continue
            if h["entity"].get("metadata", {}).get("route", "persona") != "persona":
                continue
            if table == MEMES and not any(t in text for t in h["entity"]["terms"].split()):
                continue
            candidates.append(dict(h, collection=table))
            if table == MEMES:
                break
        if rerank:
            candidates.sort(key=lambda h: (selected(h), h["distance"] + .06 * preference(h, mode)), reverse=True)
        hits.extend(candidates[:limit])
    if merge:
        hits = rank_facts(text, hits, selected, prefer_original=mode == "观点")
    return deduplicate(hits, selected)


def selected(h):
    """统一应用集合阈值和角色旧帖排除表。"""
    if h.get("collection") == FICTION:
        return (h.get("branch") in ("常规资料", "IF 支线") and not h.get("skip")
                and h["distance"] >= THRESHOLD and h["entity"]["metadata"]["label"] == "星际猎手")
    return eligible(h, OC_IDS, THRESHOLD, BACKGROUND_THRESHOLD)
