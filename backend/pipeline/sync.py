"""共用向量导入流程。先核验所有集合再写缺失记录，不自动覆盖、删除旧主键。"""
from backend.style_store import embed, vector, check_space

def parts(seq,n):
    """将记录按给定批量分组，保留末尾不足一批的记录。"""
    for i in range(0,len(seq),n):
        yield seq[i:i+n]


def read(c,table,rows, *, strict=True):
    """强一致回读主键、字段与向量，发现意外差异时停止。"""
    expected={r["id"]:r for r in rows}
    saved={}
    for ids in parts(list(expected),128):
        for raw in c.get(table,ids=ids,output_fields=list(rows[0])+["embedding"],consistency_level="Strong"):
            row=dict(raw)
            v=vector(row.pop("embedding"))
            if row!=expected[row["id"]]:
                raise ValueError(f"{table} 已有切片发生变化，未覆盖 {row['id']}")
            saved[row["id"]]=v
    total=c.query(table,filter="",output_fields=["count(*)"],consistency_level="Strong")[0]["count(*)"]
    if not strict and total != len(saved):
        print(table, "保留本次清单以外的记录", total - len(saved))
    elif total!=len(saved):
        raise ValueError(f"{table} 有额外记录，保留原数据待核查")
    return saved



def sync(c, groups, description, create, render, *, allow, cache=None, strict=True, verify_only=False):
    """先预检，再分批复用或生成向量，最后强一致回读所有主键和向量。"""
    check_space()
    cache = {} if cache is None else cache
    pending = {}
    for table, rows in groups.items():
        if len({r["id"] for r in rows}) != len(rows):
            raise ValueError(f"{table} 主键重复")
        saved = {}
        if c.has_collection(table):
            if c.describe_collection(table)["description"] != description:
                raise ValueError(f"{table} 集合版本不匹配")
            c.load_collection(table)
            saved = read(c, table, rows, strict=strict)
        pending[table] = [r for r in rows if r["id"] not in saved]
        cache.update((render(r), saved[r["id"]]) for r in rows if r["id"] in saved)
        print(table, "已核验", len(saved), "缺失", len(pending[table]), flush=True)
    if verify_only and any(pending.values()):
        raise RuntimeError("缺少切片，未写库")
    if not allow and any(render(r) not in cache for rows in pending.values() for r in rows):
        raise RuntimeError("缺少向量，允许付费生成时追加 --embed")
    for table, missing in pending.items():
        if not missing:
            continue
        if not c.has_collection(table):
            create(c, table)
            c.load_collection(table)
        for batch in parts(missing, 10):
            texts = list(dict.fromkeys(text for text in map(render, batch) if text not in cache))
            if texts:
                if not allow:
                    raise RuntimeError("未授权向量化")
                cache.update(zip(texts, map(vector, embed(texts)), strict=True))
            c.insert(table, data=[dict(r, embedding=cache[render(r)]) for r in batch])
        c.flush(table)
        saved = read(c, table, groups[table], strict=strict)
        for row in groups[table]:
            actual = saved.get(row["id"])
            if actual is None or any(abs(a-b)>1e-6 for a,b in zip(actual, cache[render(row)])):
                raise ValueError(f"{table} 回读向量不一致")
    return pending
