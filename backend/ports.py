"""应用层依赖的行为约定。函数可直接注入，测试时用本地替身替换外部服务。"""
from typing import Protocol, Callable

Embed = Callable[[list[str]], list[list[float]]]
Complete = Callable[[str, list[dict]], str]


class Search(Protocol):
    """检索只需要搜索能力，不授予建表和写入能力。"""

    def search(self, table, **params):
        """按集合查询，返回每个输入的候选列表。"""
        ...


class Memory(Protocol):
    """以角色为键管理本次对话。"""

    def history(self, role: str) -> list[dict]:
        """返回指定角色的可写消息列表。"""
        ...

    def clear(self):
        """重置所有会话。"""
        ...
