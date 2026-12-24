"""离线构建知识切片：重读两个微博来源，逐帖审核并切成可向量化的片段。

输入：data/weibo_data/{蒲熠星,啊噗的记忆盒子} 的原始日存档（只读，不修改原始文件）。
输出：datasets/knowledge-<内容哈希>/ 下的 audit.jsonl（逐帖审核决策）、chunks.jsonl（切片正文）、stats.json。
入口：python -B -m scripts.build_knowledge；scripts/import_knowledge.py 导入前也会调用 build()。
规则：长帖优先按段落和句界切分，每片不超过 420 字；含隐私、链接或归属不清的内容被拦下。
"""
import json
import hashlib
import re
from collections import Counter
from backend.pipeline.dataset import ROOT, classify, read_records, META
from backend.pipeline.cache import Manifest

# 按原帖核对的称呼、双关和作品线索。保留原文，不猜测梗的含义。
TERMS = {
    "5015795492980480": "瓜裟 刮痧 袈裟",
    "4994180529002175": "三个瓜 三只瓜 瓜瓜家族",
    "4949539700082984": "瓜氏小妹 瓜鸹乐",
    "4503003949822102": "42岁",
    "4940081158164868": "蒲维修 蒲恰恰 蒲啰旺司 蒲通银 蒲鱼儿",
    "5035159344124022": "蒲通人",
    "5095492759585541": "野火在蔓延 萨特的杯子",
}
PRIVATE = re.compile(r'私信|私聊|聊天截图|聊天记录如下|微信号|手机号|群号|(?:^|\D)1[3-9]\d{9}(?!\d)|[\w.+-]+@[\w.-]+\.[A-Za-z]+')
NOISE = re.compile(r'展开全文|微博正文|微博抽奖平台|中奖者|转发微博|文案见|记忆盒子|赞过的微博|复刻微博|补档|[<>]|https?://')


def chunks(t, limit=420):
    """优先保留段落，其次句界。拼接切片可还原清洗正文。"""
    while len(t) > limit:
        stops = [m.end() for m in re.finditer(r'[\n。！？；]', t[:limit])]
        cut = stops[-1] if stops and stops[-1] >= limit//2 else limit
        yield t[:cut]
        t = t[cut:]
    if t:
        yield t


def approve(r):
    """二次审核正文，返回可用文本和审核原因。"""
    t = r["clean_text"]
    if r["category"] in ("duplicates", "excluded"):
        return "", r["reason"]
    if PRIVATE.search(r["raw_text"]) or META.search(r["raw_text"]):
        return "", "隐私或整理内容"
    if r["category"] == "review":
        if r["date_source"] not in ("official", "caption") or r.get("similar_to"):
            return "", r["reason"]
        if r["has_repost"] or NOISE.search(t) or re.search(r"转发|恭喜@|回复@|//@|// @", t):
            return "", "转发归属或内容边界待核实"
        if r["source"]=="memory_box" and re.search(r"@|【|#|互动", t):
            return "", "整理账号引用待核实"
        t = re.sub(r"@\s*[\w·-]+", " ", t).strip()
        t = re.sub(r"&(?:amp|nbsp|lt|gt);", " ", t).strip()
        if len(re.findall(r"[\u4e00-\u9fffA-Za-z]",t)) < 5 or re.search(r"@|#|[【】]",t):
            return "", "边界不清或独立信息不足"
    # 已核实的两篇英文作品名和一条电影排序使用了尖括号。
    if r["weibo_id"] in {"5147087710196523", "5153580492260352", "4560737223841732"}:
        t = t.replace("<", "＜").replace(">", "＞")
    if NOISE.search(t) or "@" in t:
        return "", "链接、版式或来源待核实"
    return t, "二审通过" if r["category"]=="review" else "通过"


def prior_chunks(folder):
    """首次迁移时复用旧快照。要求片号连续、片数完整并且拼接正文完全相同。"""
    result = {}
    for path in folder.glob("knowledge-*/chunks.jsonl"):
        groups = {}
        for line in path.read_text(encoding="utf8").splitlines():
            r = json.loads(line)
            groups.setdefault(r["id"].rsplit("_", 1)[0], []).append(r)
        for rows in groups.values():
            if all(r["chunk_index"] == i and r["chunk_count"] == len(rows) and
                   0 < len(r["text"]) <= 420 for i, r in enumerate(rows)):
                parts = [r["text"] for r in rows]
                result["".join(parts)] = parts
    return result


def build():
    """校验来源、复用已有切片并生成版本化知识快照。"""
    rows, snaps = read_records(images=True)
    cache = Manifest("knowledge-v1")
    prior = {} if cache.previous else prior_chunks(ROOT / "datasets")
    groups = classify(rows)
    seen, pieces, audit = {}, [], []
    for r in sorted(rows,key=lambda r:r["category"]=="review"):
        text, reason = approve(r)
        key = re.sub(r"\s+", "", text)
        duplicate = r.get("duplicate_of","")
        if key and key in seen:
            duplicate = seen[key]
            text, reason = "", "二审后重复"
        parts = cache.reuse(text, lambda: prior.get(text) or list(chunks(text))) if text else []
        if parts:
            seen[key] = r["id"]
        refs = r["images"]
        audit.append(dict(id=r["id"], previous=r["category"], reason=reason, count=len(parts),
                          duplicate_of=duplicate, source_path=r["source_path"], images=refs))
        for i, part in enumerate(parts):
            pieces.append(dict(id=f"{r['id']}_{i}", weibo_id=r["weibo_id"], source=r["source"],
                               source_path=r["source_path"], chunk_index=i, chunk_count=len(parts),
                               original_date=r["original_date"], archive_date=r["archive_time"][:10],
                               date_source=r["date_source"], text=part, topics=r["topics"],
                               terms=TERMS.get(r["weibo_id"],""), has_image=r["has_image"]))
    if len(audit)!=len(rows) or len({p["id"] for p in pieces})!=len(pieces):
        raise ValueError("记录缺失或切片主键冲突")
    stats=dict(total=len(rows), snapshots=len(snaps), before={k:len(v) for k,v in groups.items()},
               accepted=dict(Counter(r["previous"] for r in audit if r["count"])),
               decisions=dict(Counter(r["reason"] for r in audit)), chunks=len(pieces),
               long_posts=sum(r["count"]>1 for r in audit),
               terms=sum(bool(p["terms"]) for p in pieces))
    files={"stats.json":json.dumps(stats,ensure_ascii=False,indent=2)}
    for k, data in [("audit",audit),("chunks",pieces)]:
        files[k+".jsonl"]="".join(json.dumps(r,ensure_ascii=False)+"\n" for r in data)
    version=hashlib.sha256("".join(files.values()).encode()).hexdigest()[:12]
    target=ROOT/"datasets"/("knowledge-"+version)
    target.mkdir(exist_ok=True)
    for name,content in files.items():
        p=target/name
        if p.exists():
            if p.read_bytes()!=content.encode():
                raise ValueError("本地快照已被修改，停止覆盖")
        else:
            with p.open("xb") as f:
                f.write(content.encode())
    cache.commit()
    print(target,stats,flush=True)
    return pieces
