"""python -B -m scripts.build_xhs 构建独立的小红书快照，不连接数据库。"""
from collections import Counter
from hashlib import sha256
import json

from backend.pipeline.xhs import ROOT, note_paths, preview


def encode(row):
    """编码单条记录。"""
    return json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"


def build():
    """生成并回读校验快照。"""
    paths = note_paths()
    if not paths:
        raise ValueError("没有找到小红书笔记")
    audit, pieces, seen = [], [], {}
    for path in paths:
        row = preview(path)
        parts = row.pop("chunks")
        reason = row.pop("reason")
        status = row.pop("status")
        key = "".join("".join(c["text"] for c in parts).split())
        duplicate = seen.get(key, "")
        if duplicate:
            status, reason, parts = "重复", "清洗后文本相同", []
        elif parts:
            seen[key] = row["note_id"]
            status = "通过"
            pieces.extend({**row, **part} for part in parts)
        audit.append(dict(note_id=row["note_id"], source_path=row["source_path"],
                          status=status, reason=reason, count=len(parts), duplicate_of=duplicate))
    if len({a["note_id"] for a in audit}) != len(paths) or len({p["id"] for p in pieces}) != len(pieces):
        raise ValueError("笔记或切片 ID 冲突")
    stats = dict(total=len(paths), chunks=len(pieces), decisions=Counter(a["status"] for a in audit),
                 reasons=Counter(a["reason"] for a in audit), distribution=Counter(a["count"] for a in audit))
    files = {"audit.jsonl": "".join(map(encode, audit)), "chunks.jsonl": "".join(map(encode, pieces)),
             "stats.json": encode(stats)}
    version = sha256("".join(files.values()).encode()).hexdigest()[:12]
    folder = ROOT / "datasets" / f"xhs-{version}"
    if not folder.exists():
        folder.mkdir()
        for name, content in files.items():
            with (folder / name).open("x", encoding="utf-8", newline="\n") as f:
                f.write(content)
    for name, content in files.items():
        if (folder / name).read_bytes() != content.encode():
            raise ValueError(f"快照回读不一致，未覆盖：{name}")
    print(folder, encode(stats))


if __name__ == "__main__":
    build()
