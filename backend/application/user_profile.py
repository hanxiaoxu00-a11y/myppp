"""聊天时按需读取本机的用户称呼，所有角色共享，不写入检索库。"""
from functools import cache

from backend.application.characters import ALIASES
from backend.config import ROOT, load


@cache
def current():
    """个人文件可选。只接受昵称和呼喊偏好，配置错误时提示字段名。"""
    name = "user.local.yaml"
    if not (ROOT / "config" / name).is_file():
        return {}
    data = load(name)
    if not isinstance(data, dict) or set(data) - {"nickname", "mirror_calls", "suffix"}:
        raise ValueError(f"{name} 请使用 user.example.yaml 中的字段")
    for field in ("nickname", "suffix"):
        value = data.get(field, "")
        if not isinstance(value, str) or not value.isprintable() or value != value.strip():
            raise ValueError(f"{name} 的 {field} 应为单行字符串，不能带首尾空格")
    calls = data.get("mirror_calls", {})
    if not isinstance(calls, dict) or any(
        role not in ALIASES or not isinstance(unit, str) or not unit or not unit.isalnum()
        for role, unit in calls.items()
    ):
        raise ValueError(f"{name} 的 mirror_calls 需要已注册的角色名和非空呼喊单位")
    return data
