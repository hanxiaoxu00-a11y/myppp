"""兼容 Chat Completions 的模型工厂和 HTTP 适配器。请求失败时不跨供应商重试。"""
import http.client
import json
from functools import partial
from io import StringIO
from urllib.parse import urlsplit
from dotenv import dotenv_values
from backend.config import ROOT, MODELS


def request(endpoint, *, provider="dashscope", **params):
    """只读选定供应商对应的密钥，按配置发送单次请求。"""
    spec = MODELS["providers"][provider]
    url = urlsplit(spec["url"])
    headers = {"Content-Type": "application/json"}
    if name := spec.get("key"):
        if url.scheme != "https":
            raise ValueError("带密钥的请求必须使用 HTTPS")
        path = ROOT / ".env"
        if not path.is_file():
            raise RuntimeError(f"项目 .env 缺少 {name}")
        with path.open(encoding="utf-8-sig") as f:
            line = next((s for s in f if s.partition("=")[0].strip() == name), "")
        key = dotenv_values(stream=StringIO(line), interpolate=False).get(name)
        if not key:
            raise RuntimeError(f"项目 .env 缺少 {name}")
        headers["Authorization"] = "Bearer " + key
    elif url.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("远程供应商需配置密钥变量名")
    connection = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    conn = connection(url.hostname, url.port, timeout=90)
    try:
        conn.request("POST", url.path.rstrip("/") + "/" + endpoint, json.dumps(params), headers)
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"{provider} {endpoint} 请求失败 HTTP {response.status}")
        return json.load(response)
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise RuntimeError(f"{provider} {endpoint} 连接或响应异常") from exc
    finally:
        conn.close()


def get_model(alias, transport=request):
    """根据别名绑定供应商和参数，不在工厂创建时读取密钥。"""
    spec = MODELS["models"].get(alias)
    if not isinstance(spec, dict) or not spec.get("model") or spec.get("provider") not in MODELS["providers"]:
        raise ValueError(f"检查 models.yaml 中的供应商和模型 ID：{alias}")
    provider = MODELS["providers"][spec["provider"]]
    if not isinstance(provider, dict) or not isinstance(provider.get("url"), str):
        raise ValueError(f"供应商缺少服务地址：{alias}")
    url = urlsplit(provider["url"])
    if url.scheme not in ("https", "http") or not url.hostname or url.username or url.query:
        raise ValueError(f"模型服务地址无效：{alias}")
    params = spec.get("params", {})
    if not isinstance(params, dict) or {"model", "messages", "provider", "endpoint"} & params.keys():
        raise ValueError(f"模型参数无效：{alias}")
    if params.get("stream"):
        raise ValueError("当前聊天接口只支持非流式响应")
    return partial(transport, "chat/completions", provider=spec["provider"], model=spec["model"], **params)


def get_model_for_role(role, transport=request):
    """角色单独指定的别名优先，其余使用默认模型。"""
    return get_model(MODELS["roles"].get(role, MODELS["default_model"]), transport)


def validate(roles):
    """启动时发现角色名拼错或已启用模型缺少配置。"""
    unknown = MODELS["roles"].keys() - set(roles)
    if unknown:
        raise ValueError(f"未注册的角色：{unknown}")
    for alias in [MODELS["default_model"], *MODELS["roles"].values()]:
        get_model(alias)


def complete(role, messages, transport=request):
    """将供应商响应还原为纯文本。"""
    try:
        return get_model_for_role(role, transport)(messages=messages)["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, AttributeError, TypeError) as exc:
        raise RuntimeError("模型响应缺少聊天正文") from exc
