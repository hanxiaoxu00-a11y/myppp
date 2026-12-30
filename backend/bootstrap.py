"""组装延迟连接的检索入口。调用方负责在会话结束时释放资源。"""
from backend.domain.catalog import TABLE, INTERACTIONS, KNOWLEDGE, MEMES, TABLES, FICTION


class LazySearch:
    """一段会话共享一条连接，无检索时不会连接数据库。"""

    def __init__(self, connect, retrieve):
        """保存工厂函数，方便离线测试替换连接。"""
        self.connect, self.retrieve, self.db = connect, retrieve, None

    def __call__(self, query, **options):
        """首次查询加载所需集合，复用连接处理后续请求。"""
        if self.db is None:
            self.db = self.connect()
            for table in (TABLE, INTERACTIONS, KNOWLEDGE, MEMES, *TABLES, FICTION):
                self.db.load_collection(table)
        return self.retrieve(self.db, query, **options)

    def close(self):
        """释放实际打开的连接。"""
        if self.db is not None:
            self.db.close()
            self.db = None
