"""将已审核的社交资料快照映射到线上六个集合，保留版本隔离和逐条回读。"""
import argparse
import json
import re
from contextlib import closing
from hashlib import sha256

from backend.config import ROOT, SETTINGS
from backend.domain.catalog import SOCIAL, TABLE, MEMES
from backend.infrastructure.milvus import create_collection
from backend.pipeline.knowledge import TERMS
from backend.pipeline.sync import sync
from backend.style_store import client, MODEL, DIM


VIDEO_SNAPSHOT = "video-persona-58ea8ab58584"
VIDEO_SOURCE = "xhs_video"


def add_video(groups, seen):
    """按构建脚本的文件顺序核验复审快照，只加入已批准的两类候选。"""
    folder = ROOT / "datasets" / VIDEO_SNAPSHOT
    names = [f"{route}.jsonl" for route in (*SOCIAL, "audit")] + ["stats.json", "review.md"]
    files = [(folder / name).read_bytes() for name in names]
    if VIDEO_SNAPSHOT != "video-persona-" + sha256(b"".join(files)).hexdigest()[:12]:
        raise ValueError("视频复审快照与版本不一致")
    for raw in files[0].splitlines():
        r = json.loads(raw)
        if (r["source"] != VIDEO_SOURCE or r["route"] != "persona" or not r["persona_eligible"]
                or r["fictional"] or r["attribution_verified"] or r["id"] in seen
                or r["reference_use"] not in {"风格", "经历", "观点", "表达"}
                or not 0 < len(r["text"]) <= 500):
            raise ValueError(f"视频候选异常 {r['id']}")
        seen.add(r["id"])
        row = social_row(r)
        groups[TABLE if r["reference_use"] == "风格" else SOCIAL["persona"]].append(row)


def social_row(r):
    """正文与视频共用字段布局，同一笔记按原帖编号去重。"""
    row = {k: r[k] for k in ("id", "source", "source_path", "original_date", "text",
                              "chunk_index", "chunk_count", "topics", "persona_eligible")}
    row["metadata"] = {k: v for k, v in r.items() if k not in row}
    row["weibo_id"] = r.get("weibo_id") or r["note_id"]
    row["terms"] = TERMS.get(row["weibo_id"], "") if r["route"] == "persona" and r["source"] != VIDEO_SOURCE else ""
    return row


def prepare():
    """先核对快照哈希、分流和主键，再构造与已上线数据一致的记录。"""
    name = SETTINGS["persona_snapshot"]
    if not re.fullmatch(r"persona-[0-9a-f]{12}", name):
        raise ValueError("无效的社交资料版本")
    folder = ROOT / "datasets" / name
    files = {k: (folder / (k+".jsonl")).read_text(encoding="utf8") for k in (*SOCIAL, "audit")}
    payload = "".join(files.values()) + (folder / "stats.json").read_text(encoding="utf8")
    version = sha256(payload.encode()).hexdigest()[:12]
    if name != "persona-"+version:
        raise ValueError("快照内容与版本不一致")
    groups = {k: [] for k in (*SOCIAL.values(), TABLE, MEMES)}
    seen = set()
    for route, table in SOCIAL.items():
        for r in map(json.loads, files[route].splitlines()):
            if (r["route"] != route or r["persona_eligible"] != (route == "persona")
                    or r["fictional"] != (route == "fiction") or r["id"] in seen
                    or not 0 < len(r["text"]) <= 500):
                raise ValueError(f"分流或切片异常 {r['id']}")
            seen.add(r["id"])
            row = social_row(r)
            groups[table].append(row)
            if row["terms"]:
                groups[MEMES].append(row)
            if (route == "persona" and len(r["text"]) <= 160 and r["chunk_count"] == 1
                    and r["label"] not in ("创作感想", "思想观点")):
                groups[TABLE].append(row)
    add_video(groups, seen)
    if not all(groups.values()):
        raise ValueError("缺少集合数据")
    return groups, f"persona-500-80/{version}/{MODEL}"


def main(style_only=False):
    """默认只校验，显式导入仅补缺，同一正文复用向量。"""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只回读核验（默认）")
    mode.add_argument("--embed", action="store_true", help="允许调用向量服务并补录缺失记录")
    args = parser.parse_args()
    groups, desc = prepare()
    if style_only:
        groups = {TABLE: groups[TABLE]}

    def create(db, table):
        """保留线上字段类型及向量维度。"""
        create_collection(db, table, desc, dict(id=128, weibo_id=64, source=32, source_path=1024,
                          original_date=16, text=4096, terms=1024), integers=("chunk_index", "chunk_count"),
                          flags=("persona_eligible",), objects=("topics", "metadata"), dim=DIM)

    with closing(client()) as db:
        sync(db, groups, desc, create, lambda row: row["text"], allow=args.embed, verify_only=not args.embed)
