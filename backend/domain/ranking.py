"""按来源、阈值和原帖 ID 选择证据，不连接数据库。"""
import re
from backend.domain.catalog import TABLE, INTERACTIONS, KNOWLEDGE, MEMES, TABLES, OC


def deduplicate(hits, selected):
    """在风格、背景和别名之间按优先级去重。"""
    # 同一篇微博优先保留命中别名的片段，避免多个集合重复注入。
    used = set()
    for table in (MEMES, KNOWLEDGE, TABLE):
        for h in hits:
            if h["collection"] != table or not selected(h):
                continue
            row = h["entity"]
            key = row.get("weibo_id")
            if key in used or (table == KNOWLEDGE and len(used) >= 2):
                h["skip"] = True
                h["filter_reason"] = "同帖去重" if key in used else "背景数量上限"
            elif key:
                used.add(key)
    return hits


def eligible(h, excluded, threshold, background):
    """根据来源和排序结果判断候选是否可以进入提示词。"""
    table = h.get("collection", TABLE)
    if table in TABLES and "rank" in h:
        return not h["skip"]
    if table == OC:
        return True
    if h["entity"].get("weibo_id") in excluded:
        return False
    threshold = background if table == KNOWLEDGE else threshold
    return not h.get("skip") and (table == MEMES or h["distance"] >= threshold)


def bigrams(text):
    """提取连续双字，避免把标点两侧误拼成关键词。"""
    return {word[i:i+2] for word in re.findall(r"\w+", text.casefold())
            for i in range(len(word)-1)}


def rank_facts(text, hits, selected, *, prefer_original=False):
    """跨库比较已合格的证据，保留题名加分，限制弱相关片段占用上下文。"""
    query = bigrams(text)
    for h in hits:
        r = h["entity"]
        matched = query & bigrams(r.get("title", "") + " " + r.get("text", ""))
        coverage = len(matched) / max(1, len(query))
        h["keyword_bonus"] = .20 * coverage
        h["combined_score"] = h.get("rank", h["distance"]) + h["keyword_bonus"]
    hits.sort(key=lambda h: (selected(h), h["combined_score"]), reverse=True)
    best = hits[0]["combined_score"]
    # 仅保护一条与问题有字面交集、已过门槛的原帖，不为无关材料放宽阈值。
    if prefer_original:
        for i, h in enumerate(hits):
            if (h["collection"] == KNOWLEDGE and selected(h) and h["keyword_bonus"] > 0
                    and h["entity"].get("source") in ("official", "xhs")
                    and h["entity"].get("metadata", {}).get("attribution_verified") is True):
                h["priority"] = "观点原帖"
                hits.insert(0, hits.pop(i))
                break
    seen, count = set(), 0
    for h in hits:
        if not selected(h):
            continue
        # 同帖切片只占一个名额；作品精确命中仍允许两条互补资料。
        post = h["entity"].get("weibo_id")
        weak = h["combined_score"] < best - .10 and h.get("reason") != "名称匹配"
        if (weak and not h.get("priority")) or count >= 3 or (post and post in seen):
            h["filter_reason"] = ("同帖去重" if post and post in seen else
                                  "证据数量上限" if count >= 3 else "综合分差过大")
            h["skip"] = True
        else:
            count += 1
            if post:
                seen.add(post)
    return hits
