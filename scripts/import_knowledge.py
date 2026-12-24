"""把知识切片和别名片段增量写入 Milvus，写入前后逐条核对。

流程：先由 backend.pipeline.knowledge 复用或补齐本地切片 → 核对 persona_style 的模型标记 →
校验/创建 persona_knowledge、persona_memes 集合 → 只补缺失主键；已有主键内容变化或集合有多余记录会停止，不覆盖。
入口：python -B -m scripts.import_knowledge（默认允许复用已有向量补缺，不调用向量化）；追加 --embed 才允许付费生成新向量。
"""
import argparse
from contextlib import closing
from backend.pipeline.sync import sync, vector
from backend.infrastructure.milvus import create_collection
from backend.style_store import client, TABLE, MODEL, KNOWLEDGE, MEMES
from backend.pipeline.knowledge import build

DESC = "weibo-knowledge-v1/"+MODEL
FIELDS = dict(id=128,weibo_id=64,source=32,source_path=1024,original_date=16,
              archive_date=16,date_source=32,text=4096,terms=1024)


def ensure(c, table):
    """按该类资料的字段定义建立缺失集合。"""
    create_collection(c, table, DESC, FIELDS, integers=("chunk_index", "chunk_count"),
                      flags=("has_image",), objects=("topics",))


def import_all(c,rows,allow_api=False):
    """复用风格库向量，同步知识和别名集合。"""
    if not rows or len({r["id"] for r in rows})!=len(rows):
        raise ValueError("切片为空或主键冲突")
    if c.describe_collection(TABLE)["description"]!="myppp-v1/"+MODEL:
        raise ValueError("风格向量模型不匹配")
    cache={}
    for r in c.query(TABLE,filter="",limit=1000,output_fields=["text","embedding"]):
        cache[r["text"]]=vector(r["embedding"])
    targets = {KNOWLEDGE: rows, MEMES: [r for r in rows if r["terms"]]}
    sync(c, targets, DESC, ensure, lambda r: r["text"], allow=allow_api, cache=cache)


def main():
    """解析费用选项并运行增量同步。"""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embed",action="store_true",help="允许付费生成新向量")
    args=parser.parse_args()
    items=build()
    with closing(client()) as db:
        import_all(db,items,args.embed)


if __name__ == "__main__":
    main()
