"""按来源、阈值和原帖 ID 选择证据，不连接数据库。"""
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
