"""离线重放本批 AI 语义边界及分类，python -B -m scripts.build_persona。"""
import json
import re
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean

from backend.pipeline.dataset import classify, read_records
from backend.pipeline.knowledge import PRIVATE, NOISE, approve
from backend.pipeline.xhs import ROOT, note_paths, read_note

DECISIONS = Path(__file__).with_name("persona_decisions.json")
OC = set(json.loads((ROOT / "data/works/oc/excluded_ids.json").read_text(encoding="utf8")))
RECOVER = {"5218883436806628", "5329360259383856"}
ROUTES = ("persona", "fiction", "promotion", "unverified")


def sources():
    """读取两个平台的审核结果。"""
    rows, _ = read_records()
    classify(rows)
    for r in rows:
        t, why = approve(r)
        if r["weibo_id"] in RECOVER and not PRIVATE.search(r["raw_text"]) and not NOISE.search(r["clean_text"]):
            t, why = r["clean_text"], "核实括号为角色名或连载预告"
        meta = {k: r[k] for k in ("source", "weibo_id", "original_date", "archive_time",
                                  "source_path", "topics", "has_image")}
        yield r["id"], meta, t, why, r.get("duplicate_of", "")
    for path in note_paths():
        meta, t, why = read_note(path)
        meta["original_date"] = meta["published_at"][:10]
        yield "xhs_" + meta["note_id"], meta, t, why, ""


def intervals(t, plan):
    """校验并重放每篇的语义切分边界。"""
    # 边界成对保存：前片结束、下一片起点，均为清洗后 Unicode 字符偏移。
    b = plan.get("boundaries", [])
    if len(b) % 2 or (len(t) <= 500) != (not b):
        raise ValueError("缺少语义切分决策或短文被拆分")
    spans = list(zip([0] + b[1::2], b[::2] + [len(t)]))
    prev = 0
    for i, (s, e) in enumerate(spans):
        if not (0 <= s < e <= len(t) and e-s <= 500 and e > prev and t[s:e].strip()):
            raise ValueError((s, e, len(t)))
        if i and not (s > spans[i-1][0] and 40 <= prev-s <= 125):
            raise ValueError("重叠范围异常")
        prev = e
    return spans


def classify_text(meta, t, label):
    """按来源及审核标签选择资料集合。"""
    if meta.get("weibo_id") in OC | RECOVER or label == "星际猎手":
        return "fiction", "星际猎手"
    if label == "引用":
        return "unverified", label
    if label == "其他创作":
        return "fiction", label
    if label in ("宣传", "商业宣传") or not label and re.search(
            r"品牌大使|代言人|购物车|双11|双十一|京东|天猫|下单|限时抢|官宣合作|天生要强|支付宝搜|重磅上市|品牌挚友|好物推荐", t):
        return "promotion", label if label in ("宣传", "商业宣传") else "商业宣传"
    if not label:
        if re.search("我觉得|我认为|我一直相信|我的理解|对我而言|我始终|我想说的是", t):
            label = "思想观点"
        elif re.search("祝你|祝大家|你们|谢谢大家|大家好|欢迎大家|评论区", t):
            label = "互动表达"
        elif re.search("今天|昨天|去年|小时候|上次|刚刚|我家|录制|出差|旅行", t):
            label = "个人经历"
        else:
            label = "人格表达"
    return ("unverified" if meta["source"] == "memory_box" else "persona"), label


DIMENSIONS = {
    "style": {"疑问句": r"[?？]", "笑声": "哈哈|嘿嘿|笑死", "感叹": r"[！!]", "口语": "啊|嘛|呗|呀|咋|嘿|咱"},
    "emotion": {"开心": "开心|高兴|快乐", "感谢": "感谢|谢谢|感激", "焦虑": "焦虑|忐忑", "难过": "难过|伤心|悲伤",
                "期待": "期待|迫不及待", "遗憾": "遗憾|可惜", "满足": "满足|这样真好"},
    "thinking": {"因果分析": "因为|所以|导致|原因", "对比": "相比|然而|相反|反而", "假设": "如果|假如|倘若",
                 "反思": "回过头|反思|才发现|后来才|我意识到"},
    "values": {"自由": "自由", "独立": "独立|自主", "好奇": "好奇", "真实": "真实|真诚", "尊重": "尊重"},
    "interaction": {"祝福": "祝大家|祝你|快乐！|愿你", "提问": "你们觉得|你觉得|猜猜|有没有人",
                    "鼓励": "加油|相信你|别怕", "分享": "分享|给大家看"},
    "themes": {"猫": "猫|瓜蛋|瓜裟|瓜鸹乐", "音乐": "歌|专辑|音乐|演唱会", "影视": "电影|影评|电视剧",
               "阅读": "阅读|读书|小说", "哲学": "萨特|哲学|存在主义|海德格尔", "游戏": "游戏|狼人杀|王者|密室",
               "工作": "工作|创业|搬砖|风投", "旅行": "游记|旅游|旅行|旅途", "创作": "创作|写作|编剧"},
    "audience": {"公众": "大家|各位|你们", "粉丝": "粉丝|同谋者", "朋友": "朋友们"},
}


def annotate(t, route, label):
    """为片段补充辅助标签。"""
    tags = {k: [v for v, pattern in mapping.items() if re.search(pattern, t)]
            for k, mapping in DIMENSIONS.items()}
    if label == "调侃":
        tags["style"].append("调侃")
    if route == "fiction":
        return ["虚构作品"], {"themes": [label]}
    if route == "promotion":
        return ["宣传"], {"themes": tags["themes"]}
    cats = ["人格表达"]
    if label in ("思想观点", "创作感想"):
        cats.append("思想观点")
    if label == "个人经历" or re.search("小时候|我家|毕业那|我曾经|我第一次", t):
        cats.append("个人经历")
    if label == "互动表达" or tags["interaction"]:
        cats.append("互动表达")
    return cats, tags


def build():
    """生成并回读校验快照。"""
    plans = json.loads(DECISIONS.read_text(encoding="utf8"))
    files = {r: [] for r in ROUTES}
    audit, seen, originals, overlaps = [], {}, {}, []
    for uid, meta, t, reason, dup in sources():
        plan = plans.get(uid, {})
        if plan and plan["digest"] != sha256(t.encode()).hexdigest()[:16]:
            raise ValueError(f"{uid} 正文有变，请复核语义决策")
        a = dict(doc_id=uid, source=meta["source"], source_path=meta["source_path"],
                 reason=reason, count=0, duplicate_of=dup, route="excluded" if not dup else "duplicate")
        audit.append(a)
        if not t:
            continue
        route, label = classify_text(meta, t, plan.get("label"))
        key = route, re.sub(r"\s+", "", t)
        if key in seen:
            a.update(duplicate_of=seen[key], route="duplicate", reason="同类清洗正文相同")
            continue
        seen[key] = uid
        originals[uid] = t
        spans = intervals(t, plan)
        a.update(route=route, count=len(spans), chars=len(t), label=label, sha256=sha256(t.encode()).hexdigest())
        for i, (s, e) in enumerate(spans):
            overlap = spans[i-1][1]-s if i else 0
            if i:
                overlaps.append(overlap)
            cats, tags = annotate(t[s:e], route, label)
            files[route].append(dict(**meta, id=f"{uid}_{i}", doc_id=uid, chunk_index=i,
                chunk_count=len(spans), start=s, end=e, overlap=overlap, text=t[s:e],
                route=route, categories=cats, label=label, tags=tags,
                label_source="AI" if plan.get("label") else "名单或规则",
                fictional=route=="fiction", persona_eligible=route=="persona",
                attribution_verified=meta["source"]!="memory_box" and label!="引用"))
    if len({a["doc_id"] for a in audit}) != len(audit) or plans.keys()-{a["doc_id"] for a in audit}:
        raise ValueError("来源主键冲突或缺少决策对应原文")
    stats = dict(inputs=Counter(a["source"] for a in audit), documents=Counter(a["route"] for a in audit),
                 chunks={k: len(v) for k, v in files.items()}, long_docs=sum(a["count"]>1 for a in audit),
                 limit=500, target_overlap=80, overlap_range=[min(overlaps), max(overlaps)],
                 mean_overlap=round(mean(overlaps), 2), tag_method="文本规则辅助，标签不代表永久人格")
    files["audit"] = audit
    payload = {k+".jsonl": "".join(json.dumps(row, ensure_ascii=False)+"\n" for row in v) for k,v in files.items()}
    payload["stats.json"] = json.dumps(stats, ensure_ascii=False, indent=2)+"\n"
    version = sha256("".join(payload.values()).encode()).hexdigest()[:12]
    folder = ROOT / "datasets" / ("persona-"+version)
    if not folder.exists():
        folder.mkdir()
        for name, content in payload.items():
            with (folder/name).open("x", encoding="utf8", newline="\n") as stream:
                stream.write(content)
    for name, content in payload.items():
        if (folder/name).read_bytes() != content.encode():
            raise ValueError(name)
    recovered, ids = defaultdict(str), set()
    for route in ROUTES:
        for line in (folder/(route+".jsonl")).read_text(encoding="utf8").splitlines():
            c = json.loads(line)
            uid, start, end = c["doc_id"], c["start"], c["end"]
            if c["id"] in ids or c["text"] != originals[uid][start:end] or start+c["overlap"] != len(recovered[uid]):
                raise ValueError(c["id"])
            ids.add(c["id"])
            recovered[uid] += c["text"][c["overlap"]:]
    if recovered != originals:
        raise ValueError("回拼校验失败")
    print(folder, stats)


if __name__ == "__main__":
    build()
