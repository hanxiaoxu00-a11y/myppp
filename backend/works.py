"""在线检索仅读取已生成的题名索引，不解析原始文档或调用切片器。"""
import json
import re
from functools import lru_cache
from backend.config import ROOT
from backend.domain.catalog import MUSIC, BOOKS, PHIL, PROFILE, OC, TABLES, BOOK


@lru_cache(maxsize=1)
def catalog():
    """启动后首次查询加载标题与别名，去掉同一作品各片中重复的词条。"""
    result = {}
    for table in TABLES:
        path = ROOT / "datasets/works_v1" / (table + ".jsonl")
        if not path.is_file():
            raise FileNotFoundError(f"缺少 {path.name}，请先离线运行 python -m scripts.import_works")
        with path.open(encoding="utf8") as lines:
            result[table] = tuple(dict.fromkeys((r["title"], r["terms"]) for r in map(json.loads, lines)))
    return result


@lru_cache(maxsize=1)
def aliases():
    """别名只标准化一次，单字匹配仍保留原始写法。"""
    return [(title, word, norm(word)) for table in (MUSIC, BOOKS, PHIL)
            for title, terms in catalog()[table] for word in terms.split("|")]


def norm(s):
    """统一大小写并去除题名匹配中的空格和标点。"""
    return re.sub(r"[\s《》！？?!，。]", "", s.casefold())


def titles(text):
    """识别作品标题，长别名优先并限制单字误匹配。"""
    key = norm(text)
    found = {}
    for title, alias, a in aliases():
        if a and a in key and (len(a) > 1 or key == a or f"《{alias}》" in text or "这首歌" in text):
            found[title] = a
    return {name for name,a in found.items() if not any(a!=b and a in b for b in found.values())}


def search(c, text, vector):
    """混合检索。题名约束优先，按相似度和阈值选片，保留剧透开关。"""
    named = titles(text)
    key = norm(text)
    spoiler = bool(re.search("可以剧透|允许剧透|读完了|讲讲结局|结局是什么", text)) and "不要" not in text
    oc = bool(re.search("哪个角色|那个角色|角色是谁|人物是谁|哪个猎手|哪位角色", text))
    topics = {title for title, terms in catalog()[PROFILE] if any(
        len(k) >= 5 and k in key for k in terms.split("|")[1:])}
    pool = []
    for table in ([OC] if oc else [MUSIC, BOOKS, PHIL, PROFILE]):
        choices = {title for title, _ in catalog()[table]} & named
        if named and not choices:
            continue
        if topics and not named and not oc and table != PROFILE:
            continue
        constraints = choices or (topics if table == PROFILE else set())
        where = "title in " + json.dumps(sorted(constraints), ensure_ascii=False) if constraints else ""
        if table == BOOKS and not spoiler:
            where = (where + " and " if where else "") + 'not (kind like "读完再看%")'
        result = c.search(table, data=[vector], limit=32, filter=where,
                          output_fields=["title", "kind", "text", "source", "terms"],
                          search_params={"metric_type": "COSINE"})[0]
        for h in result:
            r = dict(h["entity"], id=h["id"])
            pool.append(dict(id=h["id"], collection=table, entity=r, distance=float(h["distance"]),
                             rank=float(h["distance"]) + (.18 if constraints else 0),
                             reason="名称匹配" if constraints else "语义检索", skip=True))
    pool.sort(key=lambda h: h["rank"], reverse=True)
    used = []
    for h in pool:
        t, r = h["collection"], h["entity"]
        if h["reason"] != "名称匹配" and h["distance"] < (.46 if oc else .55):
            continue
        if used and not named and not oc and (t, r["title"]) != used[0]:
            continue
        if oc and used and h["rank"] < pool[0]["rank"] - .10:
            continue
        if used.count((t, r["title"])) >= (2 if named else 1):
            continue
        h["skip"] = False
        used.append((t, r["title"]))
        if len(used) == 3:
            break
    return [h for h in pool if not h["skip"]] + [h for h in pool if h["skip"]][:2]


# 调用旧版离线接口时才加载切片模块，日常聊天不导入构建管线。
def __getattr__(name):
    """仅为旧调用者提供指定的离线操作。"""
    if name not in {"build", "passage", "local_ranges"}:
        raise AttributeError(name)
    from backend.pipeline import works
    return getattr(works, name)
