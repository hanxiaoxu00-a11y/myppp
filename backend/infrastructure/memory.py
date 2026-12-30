"""默认记忆实现只使用进程内存，退出即释放。"""
from backend.config import HISTORY_TURNS


class Session:
    """每个实例属于一个会话，角色之间不共享消息。"""

    def __init__(self, archive=None):
        """按需创建各角色的空历史。"""
        self._messages = {}
        self.archive = archive

    def history(self, role):
        """取出该角色的消息列表。"""
        if role not in self._messages:
            self._messages[role] = self.archive.recent(role, HISTORY_TURNS) if self.archive else []
        return self._messages[role]

    def clear(self):
        """清除当前会话的全部角色记录。"""
        if self.archive:
            self.archive.new_session()
        self._messages.clear()
