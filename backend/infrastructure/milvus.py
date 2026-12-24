"""本地 Milvus 连接、集合结构与风格记录转换。"""
from backend.config import SETTINGS
from backend.domain.catalog import TABLE

URI = SETTINGS["milvus"]["uri"]
DB = SETTINGS["milvus"]["database"]

def client():
    """创建连接指定数据库的 Milvus 客户端。"""
    from pymilvus import MilvusClient
    return MilvusClient(uri=URI, db_name=DB, timeout=12)


def create_table(c, model, dim):
    """核对风格集合版本，仅在缺失时建表。"""
    if c.has_collection(TABLE):
        info = c.describe_collection(TABLE)
        if info["description"] != "myppp-v1/"+model:
            raise RuntimeError("向量模型或表结构不匹配，已停止，原集合未改动")
        return
    create_collection(c, TABLE, "myppp-v1/" + model,
                      dict(id=128, weibo_id=64, source=32, original_date=16, archive_date=16,
                           quality=32, source_path=1024, text=4096),
                      integers=("year", "chunk_index"), flags=("has_image",),
                      objects=("topics", "emotions", "style_tags"), dim=dim)


def create_collection(c, table, description, fields, *, integers=(), flags=(), objects=(), dim=1024):
    """统一集合结构和余弦索引，保留每个集合的字段长度、类型和版本。"""
    from pymilvus import DataType as T
    schema = c.create_schema(auto_id=False, enable_dynamic_field=False, description=description)
    for name, size in fields.items():
        schema.add_field(name, T.VARCHAR, max_length=size, is_primary=name == "id")
    for kind, names in ((T.INT64, integers), (T.BOOL, flags), (T.JSON, objects)):
        for name in names:
            schema.add_field(name, kind)
    schema.add_field("embedding", T.FLOAT_VECTOR, dim=dim)
    index = c.prepare_index_params()
    index.add_index(field_name="embedding", index_type="FLAT", metric_type="COSINE")
    c.create_collection(table, schema=schema, index_params=index, consistency_level="Strong")


def entity(r, vector=None):
    """将已审核的核心语料映射成风格集合记录。"""
    row = dict(id=r["id"]+"_0", weibo_id=r["weibo_id"], source=r["source"],
                original_date=r["original_date"], archive_date=r["archive_time"][:10],
                year=int(r["original_date"][:4]), text=r["clean_text"], quality=r["category"],
                topics=r["topics"], emotions=[], style_tags=[], chunk_index=0,
                source_path=r["source_path"], has_image=r["has_image"])
    if vector is not None:
        row["embedding"] = vector
    return row
