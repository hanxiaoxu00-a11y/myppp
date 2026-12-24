"""把核心风格语料向量化并导入 Milvus 的 persona_style 集合。

用途：默认读取快照 datasets/weibo-ca3e8e52fb49/core.jsonl，调用百炼 text-embedding-v4 生成 1024 维向量，
只插入缺失主键，写入后回读全部主键与正文校验；不会删除本次清单之外的旧记录。
入口：python -B -m scripts.import_style；需要 Milvus 和 .env 的 DASHSCOPE_API_KEY，会产生 Embedding 费用。
数据重新生成出新的哈希目录后，需要同步修改config/settings.yaml 的 style_snapshot。
"""
import json
from contextlib import closing
from backend.config import SETTINGS
from backend.pipeline.sync import sync
from backend.style_store import ROOT, TABLE, MODEL, client, create_table, entity


def main():
    """把核心风格语料向量化并导入 Milvus 的 persona_style 集合。"""
    path = ROOT / "datasets" / SETTINGS["style_snapshot"] / "core.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    ids = {r["id"]+"_0" for r in rows}
    if len(ids) != len(rows) or not all(r["category"] == "core" and r["clean_text"] for r in rows):
        raise ValueError("核心数据异常")
    entries = [entity(r) for r in rows]
    with closing(client()) as c:
        sync(c, {TABLE: entries}, "myppp-v1/" + MODEL,
             lambda db, table: create_table(db, MODEL, 1024), lambda r: r["text"],
             allow=True, strict=False)


if __name__ == "__main__":
    main()
