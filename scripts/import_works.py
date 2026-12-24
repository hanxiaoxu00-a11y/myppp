"""生成作品切片和本地行号索引。--embed 仅补齐缺失摘要，--check 从 Milvus 回读验证。"""
import argparse
import json
from contextlib import closing
from backend.infrastructure.milvus import create_collection
from backend.style_store import client, ROOT, MODEL
from backend.pipeline.cache import Manifest
from backend.pipeline.works import build, local_ranges, passage
from backend.pipeline.sync import sync

DESC = "myppp-works-v1/"+MODEL
FIELDS = {"id":256,"title":256,"kind":512,"source":1024,"terms":2048,"text":4096}


def ensure(c, table):
    """按该类资料的字段定义建立缺失集合。"""
    create_collection(c, table, DESC, FIELDS)


def main():
    """生成作品切片和本地行号索引。--embed 仅补齐缺失摘要，--check 从 Milvus 回读验证。"""
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--embed",action="store_true")
    mode.add_argument("--check",action="store_true")
    args = parser.parse_args()
    cache = Manifest("works-v1")
    groups = build(cache)
    for t, rows in groups.items():
        for r in rows:
            if any(len(r[k].encode())>n for k,n in FIELDS.items()):
                raise ValueError(t+r["id"])
    if not args.check:
        output = ROOT/"datasets/works_v1"
        output.mkdir(exist_ok=True)
        for name,rows in {**groups, "local_ranges":list(local_ranges(cache))}.items():
            data = "".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows)
            path = output/(name+".jsonl")
            if not path.exists() or path.read_text(encoding="utf8")!=data:
                path.write_text(data,encoding="utf8")
            print(name,len(rows),flush=True)
        cache.commit()
    if args.embed or args.check:
        with closing(client()) as c:
            sync(c, groups, DESC, ensure, passage, allow=args.embed, verify_only=args.check)


if __name__ == "__main__":
    main()
