"""默认记忆实现只使用进程内存，退出即释放。"""
from collections import defaultdict


class Session:
    """每个实例属于一个会话，角色之间不共享消息。"""

    def __init__(self):
        """按需创建各角色的空历史。"""
        self._messages = defaultdict(list)

    def history(self, role):
        """取出该角色的消息列表。"""
        return self._messages[role]

    def clear(self):
        """清除当前会话的全部角色记录。"""
        self._messages.clear()
