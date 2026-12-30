"""离线重放视频审核。python -B -m scripts.build_video_persona
ranges 每行依次为起始句号(从0计)、类别、理由，或起始句号、人格类别及 DIMS 七列。
boundary 为长区间首句、前片结束句(不含)、后片首句。
resume 为相邻本人语义段的重叠起点映射。所有偏移均为左闭右开。
"""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANS = Path(__file__).with_name("video_persona_decisions.json")
DIMS = "themes style thinking humor emotion values interaction".split()
LABELS = {"人格表达", "互动表达", "调侃", "思想观点", "个人经历"}
OTHER = {"疑": ("unverified", "归属待核"), "误": ("unverified", "识别待核"),
         "引": ("unverified", "他人或引用"), "广": ("promotion", "宣传"),
         "星": ("fiction", "星际猎手"), "虚": ("fiction", "其他创作"),
         "排": ("excluded", "无效或配乐")}
ROUTES = ("persona", "fiction", "promotion", "unverified")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def parse(raw, uid):
    # 正文坐标排除 Markdown 结构与换行，另存原文件字符偏移以便无损定位。
    lines = raw.decode("utf-8-sig").splitlines(keepends=True)
    title = lines[0].strip().removeprefix("# ")
    date, sep, rest = title.partition(" ")
    if not sep or not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
        date = ""
    else:
        title = rest
    blocks, parts, pos, offset = [], [], 0, 0
    for i, line in enumerate(lines):
        content = line.rstrip("\r\n")
        if content.startswith("## "):
            start, end = content[3:].split(" · ")[0].split(" — ")
            blocks.append(dict(start=start, end=end))
        elif i >= 4 and content:
            check(blocks and not content.startswith("#"), uid)
            parts.append(dict(start=pos, end=pos+len(content), raw_start=offset,
                              block=len(blocks)-1, text=content))
            pos += len(content)
        offset += len(line)
    text = "".join(p.pop("text") for p in parts)
    cuts = [0]+[m.end() for m in re.finditer(r"[^。！？]*[。！？]|[^。！？]+$", text)]
    check(text and cuts[-1] == len(text), uid)
    meta = dict(video_id=uid, note_id=uid, source="xhs_video", title=title if title != uid else None,
                original_date=date, published_at=date or None, time_precision="字幕段",
                doc_id="xhs_video_"+uid)
    return meta, text, cuts, parts, blocks


def classify(row):
    a, code, *info = row
    if code in OTHER:
        route, label = OTHER[code]
        reason, = info
        return dict(route=route, label=label, reason=reason, tags={}, categories=[],
                    speaker={"引": "他人或引用", "星": "作品相关", "虚": "角色相关"}.get(code, "未确认"))
    check(code in LABELS and len(info) == len(DIMS), row)
    tags = {k: [] if v == "-" else v.split("、") for k,v in zip(DIMS,info)}
    tags["audience"] = ["观众"]
    tags["scene"] = ["公开口播"]
    tags["delivery"] = ["即兴或脚本未核"]
    cats = ["人格表达"]
    if code != "人格表达":
        cats.append("互动表达" if code == "调侃" else code)
    return dict(route="persona", label=code, reason="上下文推定本人，未核声",
                tags=tags, categories=cats, speaker="蒲熠星（文本推定）")


def build_one(path, plan):
    uid, raw = path.stem, path.read_bytes()
    check(digest(raw) == plan["sha256"], f"{uid} 原稿变动，需重新审核")
    meta, text, cuts, parts, blocks = parse(raw, uid)
    meta.update(source_path=path.relative_to(ROOT).as_posix(), source_sha256=plan["sha256"])
    rows = plan["ranges"]
    starts = [r[0] for r in rows]+[len(cuts)-1]
    check(starts[0] == 0 and starts == sorted(set(starts)), uid)
    boundary = plan.get("boundary")
    audit = dict(**meta, chars=len(text), paragraphs=parts, blocks=blocks, ranges=[])
    chunks = []
    for row, b in zip(rows, starts[1:]):
        a = row[0]
        s, e = cuts[a], cuts[b]
        attr = classify(row)
        route = attr["route"]
        review = plan.get("review", {}).get(str(a))
        if review:
            attr["review"] = review
        check((review or {}).get("use") is not None if route == "persona"
              else not (review or {}).get("use"), (uid, a))
        attr["reference_use"] = (review or {}).get("use", "隔离")
        if route == "persona" and "scene" in plan:
            attr["tags"]["scene"] = [plan["scene"]]
            if plan["scene"] in {"新年致辞", "喜剧表演"}:
                attr["tags"]["delivery"] = ["疑似脚本"]
        pending = "待核" in text[s:e]
        check(not (route == "persona" and (pending or "【画面" in text[s:e])), uid)
        t = [p["block"] for p in parts if p["start"] < e and p["end"] > s]
        entry = dict(**attr, start=s, end=e, pending=pending, time_start=blocks[t[0]]["start"],
                     time_end=blocks[t[-1]]["end"], ids=[])
        audit["ranges"].append(entry)
        if route == "excluded":
            continue
        spans = [(s,e)]
        resume = plan.get("resume", {}).get(str(a))
        if resume is not None:
            previous = audit["ranges"][-2]
            check(previous["route"] == route == "persona" and
                  previous["start"] < cuts[resume] < s and previous["end"] == s, uid)
            spans = [(cuts[resume], e)]
        if boundary and boundary[0] == a:
            _, end, start = boundary
            check(a < start < end < b and e-s > 500, uid)
            spans = [(s,cuts[end]), (cuts[start],e)]
            boundary = None
        last = s
        for i,(x,y) in enumerate(spans):
            overlap = last-x
            check(0 < y-x <= 500 and (not overlap or 40 <= overlap <= 125), (uid,a,x,y,overlap))
            index = len(chunks)
            key = f"{meta['doc_id']}_{index}"
            entry["ids"].append(key)
            touched = [p["block"] for p in parts if p["start"] < y and p["end"] > x]
            chunks.append(dict(**meta, **attr, id=key, chunk_index=index, start=x, end=y,
                               text=text[x:y], overlap=overlap, time_start=blocks[touched[0]]["start"],
                               time_end=blocks[touched[-1]]["end"], topics=attr["tags"].get("themes", []),
                               fictional=route=="fiction", persona_eligible=route=="persona",
                               attribution_verified=False, label_source="AI", evidence_span=[s,e]))
            last = y
    check(boundary is None, uid)
    for c in chunks:
        c["chunk_count"] = len(chunks)
    return audit, chunks


def verify(audits, chunks):
    by_id = {c["id"]: c for c in chunks}
    check(len(chunks) == len(by_id), "重复切片")
    for doc in audits:
        uid = doc["video_id"]
        raw = (ROOT/doc["source_path"]).read_bytes()
        check(digest(raw) == doc["source_sha256"], uid)
        original = raw.decode("utf-8-sig")
        text = "".join(original[p["raw_start"]:p["raw_start"]+p["end"]-p["start"]]
                       for p in doc["paragraphs"])
        cursor = 0
        for j,r in enumerate(doc["ranges"]):
            check(cursor == r["start"] < r["end"] <= len(text), uid)
            check(bool(r["ids"]) == (r["route"] != "excluded"), uid)
            for key in r["ids"]:
                c = by_id.pop(key)
                x,y = c["start"], c["end"]
                if x < r["start"]:
                    prev = doc["ranges"][j-1]
                    check(j and prev["route"] == r["route"] == "persona" and x > prev["start"], key)
                check(c["video_id"] == uid and c["route"] == r["route"] and
                      c["persona_eligible"] == (r["route"] == "persona") and
                      0 <= x <= cursor < y <= r["end"] and
                      (x == cursor or 40 <= cursor-x <= 125) and
                      cursor-x == c["overlap"] and c["text"] == text[x:y] and
                      0 < len(c["text"]) <= 500, key)
                cursor = y
            if not r["ids"]:
                cursor = r["end"]
            check(cursor == r["end"], uid)
        check(cursor == len(text) == doc["chars"], uid)
    check(not by_id, "未登记切片")


def prepare():
    plans = json.loads(PLANS.read_text("utf8"))
    paths = sorted((ROOT/"data/XHS_data/蒲熠星").glob("????-??/video/*.md"))
    check(len(paths) == len(plans) == 93 and {p.stem for p in paths} == set(plans), "视频清单变动")
    audits, chunks = [], []
    for path in paths:
        doc, items = build_one(path, plans[path.stem])
        audits.append(doc)
        chunks.extend(items)
    verify(audits, chunks)
    return audits, chunks


def payload(audits, chunks):
    groups = {k:[c for c in chunks if c["route"] == k] for k in ROUTES}
    stats = dict(videos=len(audits), chars=sum(d["chars"] for d in audits),
                 reference_use=Counter(c["reference_use"] for c in groups["persona"]),
                 reviewed=Counter(r["route"] for d in audits for r in d["ranges"] if "review" in r),
                 chunks={k:len(v) for k,v in groups.items()},
                 labels=Counter(c["label"] for c in groups["persona"]),
                 videos_by_route={}, chars_by_route={}, overlaps=Counter(c["overlap"] for c in chunks if c["overlap"]),
                 limit=500, target_overlap=80, verified_speakers=0)
    for k in (*ROUTES, "excluded"):
        rows = [(d["video_id"],r) for d in audits for r in d["ranges"] if r["route"] == k]
        stats["videos_by_route"][k] = len({uid for uid,_ in rows})
        stats["chars_by_route"][k] = sum(r["end"]-r["start"] for _,r in rows)
    groups["audit"] = audits
    files = {k+".jsonl": "".join(json.dumps(r,ensure_ascii=False)+"\n" for r in v)
             for k,v in groups.items()}
    files["stats.json"] = json.dumps(stats,ensure_ascii=False,indent=2)+"\n"
    lines = ["# 视频字幕审核清单", "", "仅限离线审核。人格候选均依据字幕上下文推定，尚未核声。"
             "时间为原字幕段包络。字符区间从零计，左闭右开，不计标题、时间行和换行。"
             "推广包括疑似植入，不代表确认商业合作。", "",
             "优先复核含待核标记、多人同场、角色名、识别异常和缺失元数据的区间。"
             "同一视频可涉及多类。排除项只登记位置，不生成切片。", ""]
    for d in audits:
        lines.extend([f"## {d['original_date'] or '日期缺失'} {d['title'] or '标题缺失'}",
                      "", f"[{d['video_id']}](../../{d['source_path']})", ""])
        for r in d["ranges"]:
            reason = r["reason"] if not r["tags"] else "、".join(v for vs in list(r["tags"].values())[:7] for v in vs)
            if "review" in r:
                review = r["review"]
                reason = " · ".join(dict.fromkeys(v for v in (
                    "复审前"+review["original"][1], r["reference_use"], reason,
                    review.get("context"), review.get("reason")) if v))
            lines.append(f"- {r['time_start']}–{r['time_end']} · [{r['start']}, {r['end']}) "
                         f"**{r['label']}** {'〔原稿待核〕' if r['pending'] else ''} {reason}")
        lines.append("")
    files["review.md"] = "\n".join(lines)
    return {k:v.encode("utf8") for k,v in files.items()}


def main():
    files = payload(*prepare())
    version = digest(b"".join(files.values()))[:12]
    folder = ROOT/"datasets"/("video-persona-"+version)
    if not folder.exists():
        folder.mkdir()
        for name, raw in files.items():
            with (folder/name).open("xb") as output:
                output.write(raw)
    for name, raw in files.items():
        check((folder/name).read_bytes() == raw, name)
    def read(name):
        return [json.loads(line) for line in (folder/(name+".jsonl")).read_bytes().splitlines()]
    verify(read("audit"), [c for k in ROUTES for c in read(k)])
    print(folder, files["stats.json"].decode())


if __name__ == "__main__":
    main()
