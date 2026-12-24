"""离线提取白名单摘要。原文区间仅供本机定位。"""
import json
import re
from backend.config import ROOT
from backend.domain.catalog import MUSIC, BOOKS, PHIL, PROFILE, OC, TABLES, BOOK
from backend.pipeline.cache import Manifest

BASE = ROOT / "data/works"
EXTRA = {"Time Reader": "与苏醒合作，2026 年 6 月 15 日发行。",
         "孙尚香": "", "戒伞": ""}


def sections(path):
    """提取二级标题、原始行号范围与章节正文。"""
    lines = path.read_text(encoding="utf8").splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("## ")]
    for start, end in zip(starts, starts[1:] + [len(lines)]):
        yield lines[start][3:], start+1, end, lines[start+1:end]


def make(table, key, title, kind, text, source, aliases=()):
    """构造含来源和检索词的标准作品切片。"""
    return dict(id=str(key), title=title, kind=kind, text=text.strip(), source=source,
                terms="|".join(dict.fromkeys([title, *aliases])))


def song_rows(song):
    """生成单首歌曲的署名、背景和经审核的词眼摘要。"""
    result = []
    t, key, path = song["title"], song["id"], song["file"]
    names = song["aliases"]
    facts = " ".join(label + " " + ("、".join(v) if isinstance(v, list) else v)
                     for field, label in [("artists","演唱"),("lyricists","作词"),("composers","作曲"),
                                          ("album","专辑"),("release_date","发行")]
                     if (v := song.get(field)))
    result.append(make(MUSIC, key, t, "曲目信息", facts+"。"+song["summary"]+
                            " 核对说明 "+song["caution"], path+"#曲目信息", names))
    result.append(make(MUSIC, key+"_wb", t, "背景·"+song["weibo_scope"],
                              song["weibo_topic"]+"。"+song["weibo_summary"], path+"#微博线索", names))
    focus = song["lyric_focus"]
    if focus["candidate"]:
        # 用户线索只记录待核状态，不把用户给出的原句或笔记放入云端摘要。
        desc = ("玉米田意象仅为待核线索，未确认作者点名词眼。" if focus["basis"]=="用户线索"
                else focus["editorial_analysis"]+" "+focus["limits"])
        result.append(make(MUSIC, key+"_focus", t, "词眼讨论·整理者解读", desc,
                                  path+"#词眼线索", names))
    return result



def chapter_rows(table, path):
    """跳过直接引文，按章节提取书籍与观点摘要。"""
    result = []
    for i,(head,line,_,lines) in enumerate(sections(path)):
        summary = []
        for part in lines:
            if not part.strip() or part.startswith((">", "[返回", "[本人微博", "**整理者理解")):
                continue
            clean = re.sub(r"\[([^]]*)\]\([^)]+\)", r"\1", part).replace("**","")
            if clean.strip():
                summary.append(clean.strip())
        label = path.stem if table == BOOKS else "观点摘要"
        if table == BOOKS and head.startswith("整理者"):
            label = "整理者对读"
        result.append(make(table, f"{path.stem}_{i}", BOOK if table == BOOKS else path.stem,
                                  label+"·"+head, " ".join(summary),
                                  f"{path.relative_to(BASE).as_posix()}:{line}"))
    return result


def build(cache=None):
    """按歌曲、章节文件和资料记录复用切片，校验主键和正文。"""
    cache = cache or Manifest("works-v1")
    groups = {t: [] for t in TABLES}
    songs = json.loads((BASE/"music.json").read_text(encoding="utf8"))
    for song in songs:
        groups[MUSIC].extend(cache.reuse(["song", song], lambda: song_rows(song)))
    for i,(t, fact) in enumerate(EXTRA.items()):
        groups[MUSIC].append(make(MUSIC, f"extra_{i}", t, "作词资料",
                              "用户整理的蒲熠星作词曲目，不能据此认定演唱者。"+fact, f"music/{t}.md"))
    known = {s["title"] for s in songs} | EXTRA.keys()
    for path in sorted((BASE/"music").glob("*.md")):
        if path.stem not in known and path.stem!="README":
            raise ValueError(f"需补充审核摘要 {path.name}")
    groups[BOOKS].append(make(BOOKS, "book_info", BOOK, "出版信息",
                               "蒲熠星著，四川文艺出版社，2023 年，长篇悬疑小说。", f"books/{BOOK}/README.md"))
    for table, folder in [(BOOKS, BASE/"books"/BOOK), (PHIL, BASE/"philosophy")]:
        for path in sorted(folder.glob("*.md")):
            if path.stem == "README":
                continue
            source = [table, path.relative_to(BASE).as_posix(), path.read_text(encoding="utf8")]
            groups[table].extend(cache.reuse(source, lambda: chapter_rows(table, path)))
    for r in json.loads((BASE/"profile/cards.json").read_text(encoding="utf8")):
        groups[PROFILE].append(cache.reuse(["profile", r], lambda: make(PROFILE, r["topic"], r["topic"], "用户整理·非原话",
                                    r["reply"], "profile/cards.json · "+r["source"], r["keys"])))
    for line in (BASE/"oc/characters.jsonl").read_text(encoding="utf8").splitlines():
        r = json.loads(line)
        groups[OC].append(cache.reuse(["oc", r], lambda: make(OC, r["id"], r["name"], r["kind"], r["text"],
                                "oc/characters.jsonl · "+str(r["source"]["id"]), r["aliases"])))
    for table,rows in groups.items():
        if not rows or len({r["id"] for r in rows})!=len(rows) or any(not r["text"] for r in rows):
            raise ValueError(f"切片缺正文或重复 {table} {[r['id'] for r in rows if not r['text']]}")
    return groups


def local_ranges(cache=None):
    """本地存行号，避免复制歌词、笔记、用户原文。"""
    for path in sorted((BASE/"music").glob("*.md")) + [BASE/"profile/01-用户补充.md"]:
        if cache is None:
            yield from ranges_for(path)
        else:
            source = ["range", path.relative_to(BASE).as_posix(), path.read_text(encoding="utf8")]
            yield from cache.reuse(source, lambda: list(ranges_for(path)))


def ranges_for(path):
    """将单篇文章分为行号范围，缓存仅保存定位信息。"""
    for head,start,end,lines in sections(path):
        if not lines:
            continue
        for n in range(start+1,end+1,12):
            yield dict(path=path.relative_to(BASE).as_posix(), section=head, start=n, end=min(n+11,end))


def passage(row):
    """拼接用于向量化的标题、类别和摘要。"""
    return f"{row['title']} {row['kind']} {row['text']}"
