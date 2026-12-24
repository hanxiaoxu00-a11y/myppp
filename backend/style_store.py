"""兼容原导入接口。向量配置独立于聊天模型，确保旧集合不会混入其他向量空间。"""
from math import hypot, isfinite
from backend.config import ROOT, MODELS
from backend.domain.catalog import TABLE, INTERACTIONS, KNOWLEDGE, MEMES
from backend.infrastructure.ai import request as dashscope
from backend.infrastructure.milvus import DB, URI, client, create_table, entity

EMBEDDING = MODELS["embedding"]
MODEL = EMBEDDING["model"]
DIM = EMBEDDING["dimensions"]
CHAT = MODELS["models"].get(MODELS["default_model"], {}).get("model")


def check_space():
    """旧版集合没有供应商字段，切换向量空间前须另建兼容集合。"""
    if (EMBEDDING["provider"], MODEL, DIM) != ("dashscope", "text-embedding-v4", 1024):
        raise ValueError("现有 Milvus 向量空间不兼容，请先单独迁移集合")


def vector(v):
    """统一校验向量维度、有限性及非零长度。"""
    out = list(map(float, v))
    if len(out) != DIM or not all(map(isfinite, out)) or not hypot(*out):
        raise ValueError("向量异常")
    return out


def embed(texts):
    """按输入序号重排响应，拒绝缺失或重复的向量。"""
    check_space()
    try:
        rows = dashscope("embeddings", input=texts, **EMBEDDING)["data"]
        data = sorted(rows, key=lambda x: x["index"])
        if [x["index"] for x in data] != list(range(len(texts))):
            raise ValueError("向量批次序号不完整")
        return [vector(x["embedding"]) for x in data]
    except (KeyError, TypeError) as exc:
        raise ValueError("向量响应格式异常") from exc
