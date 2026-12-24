"""重建相册选片索引：扫描微博存档和图片，写入 storage/myppp.db。

输入：data/weibo_data/{蒲熠星,啊噗的记忆盒子} 下的日存档 Markdown 与图片。
输出：storage/myppp.db 的 photos、files、links 三张表；photos 中已有的人工状态按内容 ID 保留，
重建只替换文件与关联记录，文件大小或修改时间变化时重新计算 SHA-256。
入口：python -B -m scripts.build_photo_index；扫描为空或存档格式异常时报错退出。
"""
import hashlib
import re
from collections import Counter
from backend.photo_service import DB, MEDIA, connect, init, safe_file, replace_index
from backend.pipeline.dataset import SOURCES, parse_day

IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\n]+)\)")


def scan():
    """扫描归档中的图片引用，核对路径并建立帖子关联。"""
    links, files = [], {}
    empty = posts = 0
    for source, folder in SOURCES.items():
        base = MEDIA / folder
        days = sorted(base.glob("????-??/????-??-??.md"))
        if not days:
            raise FileNotFoundError(base)
        for md in days:
            if not md.resolve().is_relative_to(base):
                raise ValueError(md)
            text = md.read_text(encoding="utf-8-sig")
            for row, block in parse_day(text, md.stem, source, include_block=True):
                names = IMAGE.findall(block)
                posts += bool(names)
                empty += bool(names and not row["raw_text"])
                for pos, name in enumerate(names, 1):
                    p = (md.parent / name).resolve()
                    if not p.is_relative_to(base):
                        raise ValueError(md)
                    links.append((p.relative_to(MEDIA).as_posix(), row["id"], row["raw_text"], pos))
        for p in base.rglob("*"):
            if p.suffix.lower() not in {".jpg", ".jpeg", ".gif", ".png", ".webp"}:
                continue
            key = p.relative_to(MEDIA).as_posix()
            if safe_file(key) != p or not p.is_file():
                continue
            files[key] = p
    print(f"含图微博 {posts}，其中无文字 {empty}，图片文件 {len(files)}", flush=True)
    return files, links


def main():
    """重建相册选片索引：扫描微博存档和图片，写入 storage/myppp.db。"""
    files, links = scan()
    DB.parent.mkdir(exist_ok=True)
    with connect() as db:
        init(db)
        old = {r["path"]: r for r in db.execute("SELECT * FROM files")}
        records = []
        for key,p in files.items():
            info = p.stat()
            size,mtime = info.st_size, info.st_mtime_ns
            cached = old.get(key)
            if cached and (cached["size"],cached["mtime"]) == (size,mtime):
                uid = cached["id"]
            else:
                h = hashlib.sha256()
                with p.open("rb") as f:
                    for chunk in iter(lambda: f.read(1024*1024), b""):
                        h.update(chunk)
                uid = h.hexdigest()
            records.append((key,uid,size,mtime))
        replace_index(db, records, links)
    refs = {r[0] for r in links}
    print("引用",len(links),"缺失路径", len(refs-files.keys()),"未关联文件",len(files.keys()-refs))
    print("唯一图片",len({r[1] for r in records}),"总字节",sum(r[2] for r in records))
    print(Counter(p.suffix for p in files.values()))
