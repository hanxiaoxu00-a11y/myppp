"""离线构建微博风格候选集：解析存档、清洗分类、输出版本化 JSONL 与报告。

输入：data/weibo_data/{蒲熠星,啊噗的记忆盒子}/YYYY-MM/YYYY-MM-DD.md（只读，跳过编辑历史快照）。
输出：datasets/weibo-<内容哈希>/ 下的 core、extended、duplicates、review、excluded 五组 JSONL，
以及 quality_report.md、style_report.md。
入口：python -B -m scripts.build_dataset；使用 Python 3.10+ 和 PyYAML，同版本内容被改过会报错不覆盖。
被谁复用：scripts/build_knowledge.py（read_records/classify 等）和 scripts/build_photo_index.py（解析函数）。
"""
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from difflib import SequenceMatcher
from statistics import median

from backend.config import ROOT, SOURCES
HEADER = re.compile(r"^### (\d\d:\d\d:\d\d)[ \t]*$", re.M)
POST_ID = re.compile(r"<!--\s*weibo_id:\s*(\d+)\s*-->")
STAMP = re.compile(
    r"^(\d{4}|\d{2})[-.*年/](\d{1,2})[-.*月/](\d{1,2})(?!\d)日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*(\d{2})(?!\d))?"
)
TOPIC = re.compile(r"#([^#\n]{1,100})#")
PROMO = re.compile(r"直播间|预约|转发抽|抽奖|上线|开售|代言|不见不散|独家|品牌|锁定|敬请期待|官宣")
META = re.compile(r"私信|赞过的微博|评论过的微博|微博互动|^点赞$|^分享(图片|视频)$|^转发微博$")
CHAT = re.compile(r"哈哈|怎么|[?？]|诶|哎|呜呜|什么|好吧|难道|[吧呀啊啦嘛呢][！!。~～]?$")


def parse_day(markdown, day, source, *, include_block=False):
    """按时间标题分块，拒绝静默漏掉 ID 或错配日期。"""
    markdown = markdown.replace("\r\n", "\n").lstrip("\ufeff")
    if not markdown.startswith(f"## {day} [{SOURCES[source]}]"):
        raise ValueError("文件日期或账号与标题不一致")
    heads = list(HEADER.finditer(markdown))
    if not heads or len(heads) != len(POST_ID.findall(markdown)):
        raise ValueError("时间标题与微博 ID 数量异常")
    for i, head in enumerate(heads):
        end = heads[i+1].start() if i+1 < len(heads) else len(markdown)
        block = markdown[head.end():end]
        uid, = POST_ID.findall(block)
        archived = datetime.fromisoformat(f"{day}T{head[1]}")
        body = re.sub(r"<!--.*?-->", "", block, flags=re.S)
        body = re.sub(r"(?m)^!\[.*$|^---[ \t]*$", "", body).strip()
        row = {
            "id": f"{source}_{uid}", "weibo_id": uid, "source": source,
            "archive_time": archived.isoformat(), "raw_text": body,
            "has_image": "![" in block,
        }
        yield (row, block) if include_block else row


def read_records(*, images=False):
    """校验日存档路径并读取源记录，跳过编辑历史和快照。"""
    rows = []
    snapshots = []
    for source, folder in SOURCES.items():
        base = ROOT / "data" / "weibo_data" / folder
        snapshots.extend(p.name for p in (base / "编辑历史").glob("????-??/*_*.md"))
        files = sorted(base.glob("????-??/*.md"))
        if not files:
            raise FileNotFoundError(base)
        for path in files:
            if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):
                raise ValueError(f"异常路径 {path.name}")
            if re.fullmatch(r"\d{4}-\d\d-\d\d_\d+", path.stem):
                snapshots.append(path.name)
                continue
            try:
                day = date.fromisoformat(path.stem)
                for row, block in parse_day(path.read_text(encoding="utf-8-sig"), day, source, include_block=True):
                    if images:
                        row["images"] = re.findall(r"!\[.*?\]\((img/[^)]+)\)", block)
                    row["source_path"] = path.relative_to(ROOT).as_posix()
                    rows.append(row)
            except ValueError as exc:
                raise ValueError(f"{path.name} 解析失败，需核对存档格式") from exc
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("发现重复的源记录 ID，请复核原始文件")
    return rows, snapshots


def extract_time(row, text):
    """区分官方与整理账号时间，没有依据时不推测原发日期。"""
    archived = datetime.fromisoformat(row["archive_time"])
    if row["source"] == "official":
        return text, archived.date().isoformat(), archived.isoformat(), "official"
    m = STAMP.match(text)
    if not m:
        return text, None, None, "missing"
    year, month, day, hour, minute = m.groups()
    try:
        original = date(int(year) + (2000 if len(year) == 2 else 0), int(month), int(day))
        if original > archived.date():
            raise ValueError
        stamp = datetime(original.year, original.month, original.day,
                         int(hour), int(minute)) if hour else None
    except ValueError:
        return text, None, None, "invalid"
    status = "caption" if hour else "date_only"
    # 半年仅作异常提示，不据此推算或覆盖原始日期。
    if not 150 <= (archived.date() - original).days <= 215:
        status = "check_gap"
    return text[m.end():].strip(), original.isoformat(), stamp.isoformat() if stamp else None, status


def prepare(row):
    """清理正文并返回初筛类别和判定原因。"""
    text = row["raw_text"].replace("\xa0", " ").replace("\u200b", "").strip()
    text, day, stamp, status = extract_time(row, text)
    text = re.sub(r"\[网页链接\]\([^)]+\)|https?://\S+", "", text)
    text = re.sub(r"(?m)^[^\n]{1,32}的(?:共创|微博)视频\s*$|^来自HUAWEI .*$", "", text)
    own, sep, _ = text.partition("//@")
    topics = TOPIC.findall(own)
    clean = TOPIC.sub("", own).replace("网页链接", "")
    clean = "\n".join(line.strip() for line in clean.splitlines() if line.strip())
    row.update(original_date=day, original_time=stamp, date_source=status,
               clean_text=clean, topics=topics, has_repost=bool(sep))
    if META.search(text) or not clean:
        return "excluded", "整理说明、空正文或无独立文字"
    if status not in {"official", "caption"}:
        return "review", "日期或时间待核对"
    if sep or re.search(r"@|转发|微博正文|展开全文|https?://|#|【", clean):
        return "review", "转发、提及或正文边界待核对"
    if not re.search(r"[\u4e00-\u9fffA-Za-z]", clean):
        return "review", "纯符号或表情"
    if PROMO.search(clean) or len(clean) > 160:
        return "extended", "宣传或长文本"
    if len(clean) <= 60 and CHAT.search(clean):
        return "core", "短句含互动或口语标记"
    return "extended", "其他表达"


def classify(rows):
    """逐条分类去重，将同日相似内容转入人工审核。"""
    groups = {k: [] for k in ("core", "extended", "duplicates", "review", "excluded")}
    seen = {}
    buckets = defaultdict(list)
    for row in rows:
        group, reason = prepare(row)
        key = re.sub(r"\s+", "", row["clean_text"])
        if group in ("core", "extended"):
            if key in seen:
                group, reason = "duplicates", "忽略空白后正文相同"
                row["duplicate_of"] = seen[key]
            else:
                seen[key] = row["id"]
                # 同日的相似文本只标记待审，保留差异。
                bucket = buckets[row["original_date"]]
                for other, uid in bucket:
                    if min(len(key), len(other)) < 10:
                        continue
                    if SequenceMatcher(None, key, other, autojunk=False).ratio() >= 0.90:
                        row["similar_to"] = uid
                        group, reason = "review", "同日近似重复"
                        break
                bucket.append((key, row["id"]))
        row.update(category=group, reason=reason)
        groups[group].append(row)
    return groups


def reports(rows, snapshots, groups):
    """输出按来源分组的质量统计和风格报告。"""
    quality = ["# 微博数据质量", "",
               f"共 {len(rows)} 条存档记录，跳过 {len(snapshots)} 份快照。", "",
               "|来源|记录|核心候选|扩展|精确重复|待审|排除|", "|---|---:|---:|---:|---:|---:|---:|"]
    style = ["# 表达特征初筛", "", "仅统计未重复的核心和扩展候选。口语规则影响分组，不能据此推断真实私聊习惯。", ""]
    for source, name in SOURCES.items():
        records = [r for r in rows if r["source"] == source]
        counts = Counter(r["category"] for r in records)
        quality.append("|" + "|".join([name, str(len(records)), *(str(counts[k]) for k in groups)]) + "|")
        texts = [r["clean_text"] for r in records if r["category"] in ("core", "extended")]
        style.extend([f"## {name}", "", f"候选 {len(texts)} 条，正文长度中位数 {median(list(map(len, texts)) or [0])} 字符。", ""])
        for label, pattern in [("换行", "\n"), ("问号", "[？?]"), ("感叹号", "[！!]"),
                               ("连续笑声", "哈{2,}"), ("省略号", r"…|\.{3,}"), ("短句（至多 30 字符）", r"(?s)^.{1,30}$")]:
            style.append(f"- {label}出现于 {sum(bool(re.search(pattern,t)) for t in texts)} 条")
        style.append("")
    for key, title in [("date_source", "日期来源与校验"), ("reason", "分类原因")]:
        quality.extend(["", f"## {title}", ""])
        quality.extend(f"- {k}　{v} 条" for k,v in Counter(r[key] for r in rows).items())
    quality.extend(["", "记忆盒子的 ID 属于整理账号。正文日期只代表文本标注，不能证明作者身份。"])
    return {"quality_report.md": "\n".join(quality), "style_report.md": "\n".join(style)}


def main():
    """离线构建微博风格候选集：解析存档、清洗分类、输出版本化 JSONL 与报告。"""
    rows, snapshots = read_records()
    groups = classify(rows)
    assert sum(map(len, groups.values())) == len(rows)
    files = reports(rows, snapshots, groups)
    for name, group in groups.items():
        files[name + ".jsonl"] = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in group)
    payload = {k: v.encode("utf-8") for k, v in files.items()}
    version = hashlib.sha256(b"\0".join(payload.values())).hexdigest()[:12]
    target = ROOT / "datasets" / f"weibo-{version}"
    if target.exists():
        if any(not (target/k).is_file() or (target/k).read_bytes() != data for k,data in payload.items()):
            raise FileExistsError("已有同版本输出不完整或被修改，保留现场，不覆盖")
    else:
        target.mkdir(parents=True)
        for name, data in payload.items():
            with (target / name).open("xb") as f:
                f.write(data)
    print(target)
    print(files["quality_report.md"])
