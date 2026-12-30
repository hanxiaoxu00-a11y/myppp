"""本机单用户的角色记忆，独立于公开知识库。"""
import sqlite3
from uuid import uuid4
from contextlib import contextmanager
from tempfile import NamedTemporaryFile
from contextlib import closing


class MemoryStore:
    """按角色和主题覆盖，编号用于精确删除。"""

    def __init__(self, path):
        """只在首次写入时建库。"""
        self.path = path

    def entries(self, role, *, include_pending=False):
        """仅返回当前角色的记忆，最近更新的排在前面。"""
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_meta'").fetchone():
                return db.execute("""SELECT id,topic,fact FROM memories
                    LEFT JOIN memory_meta ON id=memory_id WHERE role=?
                    AND (? OR coalesce(status,'有效')='有效') ORDER BY id DESC""",
                    (role, include_pending)).fetchall()
            return db.execute("SELECT id,topic,fact FROM memories WHERE role=? ORDER BY id DESC",
                              (role,)).fetchall()

    @staticmethod
    def _facts_table(db):
        db.execute("""CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL,
            topic TEXT NOT NULL, fact TEXT NOT NULL, UNIQUE(role, topic))""")

    @staticmethod
    def _metadata(db):
        db.execute("""CREATE TABLE IF NOT EXISTS memory_meta (
            memory_id INTEGER PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
            method TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def details(self, role):
        if not self.path.exists():
            return {}
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_meta'").fetchone():
                return {}
            return {i: (method, status, stamp) for i, method, status, stamp in db.execute(
                """SELECT id,method,status,created_at FROM memories JOIN memory_meta ON id=memory_id
                   WHERE role=?""", (role,))}

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def enable_queue(self):
        with self._transaction() as db:
            self._metadata(db)
            db.execute("""CREATE TABLE IF NOT EXISTS memory_queue (
                message_id INTEGER PRIMARY KEY REFERENCES chat_message(id),
                lease TEXT, claimed_at INTEGER)""")

    def claim(self, size):
        """同角色按先后顺序取整批。进程异常退出后十分钟可重新领取。"""
        with self._transaction() as db:
            db.execute("""UPDATE memory_queue SET lease=NULL
                WHERE claimed_at < strftime('%s','now') - 600""")
            rows = db.execute("""SELECT t.role,m.id,m.content FROM memory_queue q
                JOIN chat_message m ON m.id=q.message_id JOIN chat_thread t ON t.id=m.thread_id
                WHERE m.sender='user' AND q.lease IS NULL ORDER BY m.id""")
            groups = {}
            for role, i, content in rows:
                batch = groups.setdefault(role, [])
                batch.append((i, content))
                if len(batch) == size:
                    token = uuid4().hex
                    db.executemany("""UPDATE memory_queue SET lease=?,claimed_at=strftime('%s','now')
                        WHERE message_id=?""", [(token, mid) for mid, _ in batch])
                    return token, role, batch

    def release(self, token):
        with self._transaction() as db:
            db.execute("UPDATE memory_queue SET lease=NULL WHERE lease=?", (token,))

    def finish(self, token, role, batch, chosen):
        """落库前重新核对领取凭据、角色、发送者、消息 ID 和完整原文。"""
        with self._transaction() as db:
            rows = db.execute("""SELECT m.id,m.content,m.created_at FROM memory_queue q
                JOIN chat_message m ON m.id=q.message_id JOIN chat_thread t ON t.id=m.thread_id
                WHERE q.lease=? AND t.role=? AND m.sender='user' ORDER BY m.id""",
                (token, role)).fetchall()
            if [(i, text) for i, text, _ in rows] != batch:
                raise ValueError("记忆来源已变化")
            for mid, text, stamp in rows:
                if mid not in chosen:
                    continue
                topic = chosen[mid]
                fact = "用户原话：" + text
                old = db.execute("SELECT id,fact FROM memories WHERE role=? AND topic=?",
                                 (role, topic)).fetchone()
                if old and old[1] == fact:
                    number = old[0]
                else:
                    status = "待确认" if old else "有效"
                    if old:
                        kind, key = topic.split("/", 1)
                        topic = f"{kind}/待确认{mid}/{key}"
                    number = db.execute("INSERT INTO memories(role,topic,fact) VALUES(?,?,?)",
                                        (role, topic, fact)).lastrowid
                    db.execute("""INSERT INTO memory_meta(memory_id,method,status,created_at)
                        VALUES(?,'模型',?,?)""", (number, status, stamp))
                db.execute("INSERT INTO memory_source VALUES(?,?)", (number, mid))
            db.execute("DELETE FROM memory_queue WHERE lease=?", (token,))

    def enable_history(self):
        """首次启用时备份已有事实库，只增表，不重写旧记忆。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "chat_thread" in tables:
                return
            if "memories" in tables:
                with NamedTemporaryFile(dir=self.path.parent, prefix="before-history-",
                                        suffix=".sqlite3", delete=False) as f:
                    backup = f.name
                with closing(sqlite3.connect(backup)) as copy:
                    db.backup(copy)
                    if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                        raise sqlite3.DatabaseError("备份校验失败")
            db.execute("BEGIN IMMEDIATE")
            self._facts_table(db)
            db.execute("""CREATE TABLE chat_thread (
                id INTEGER PRIMARY KEY, role TEXT NOT NULL, active INTEGER DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("CREATE UNIQUE INDEX active_role ON chat_thread(role) WHERE active=1")
            db.execute("""CREATE TABLE chat_message (
                id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL REFERENCES chat_thread(id),
                sender TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("CREATE INDEX recent_messages ON chat_message(thread_id,id)")
            db.execute("""CREATE TABLE memory_source (
                memory_id INTEGER REFERENCES memories(id) ON DELETE CASCADE,
                message_id INTEGER REFERENCES chat_message(id), PRIMARY KEY(memory_id,message_id))""")

    def recent(self, role, turns):
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            rows = db.execute("""SELECT sender,content FROM chat_message
                WHERE thread_id=(SELECT id FROM chat_thread WHERE role=? AND active=1)
                ORDER BY id DESC LIMIT ?""", (role, turns * 2)).fetchall()
            return [dict(role=r, content=c) for r, c in reversed(rows)]

    def new_session(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("UPDATE chat_thread SET active=0 WHERE active=1")

    def sources(self, role, number):
        """只读当前角色的用户原话，兼容尚未开启历史的旧库。"""
        if not self.path.exists():
            return None
        with closing(sqlite3.connect(self.path, timeout=1)) as db:
            if not db.execute("SELECT 1 FROM memories WHERE role=? AND id=?", (role, number)).fetchone():
                return None
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_source'").fetchone():
                return []
            return db.execute("""SELECT t.id,m.id,m.created_at,m.content FROM memory_source s
                JOIN chat_message m ON m.id=s.message_id JOIN chat_thread t ON t.id=m.thread_id
                WHERE s.memory_id=? AND t.role=? AND m.sender='user' ORDER BY m.id""",
                (number, role)).fetchall()

    def save(self, role, facts, *, dialogue=None, enqueue=False):
        """同轮消息、事实和来源原子提交。只有用户消息可作为事实依据。"""
        if not facts and dialogue is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            self._facts_table(db)
            if dialogue is not None:
                question, answer = dialogue
                db.execute("INSERT OR IGNORE INTO chat_thread(role) VALUES(?)", (role,))
                thread = db.execute("SELECT id FROM chat_thread WHERE role=? AND active=1",
                                    (role,)).fetchone()[0]
                db.execute("UPDATE chat_thread SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (thread,))
                insert = "INSERT INTO chat_message(thread_id,sender,content) VALUES(?,?,?)"
                user_id = db.execute(insert, (thread, "user", question)).lastrowid
                db.execute(insert, (thread, "assistant", answer))
                if enqueue:
                    db.execute("INSERT INTO memory_queue(message_id) VALUES(?)", (user_id,))
            if facts:
                self._metadata(db)
            for topic, fact in facts.items():
                previous = []
                if dialogue is not None:
                    previous = db.execute("""SELECT message_id FROM memory_source s
                        JOIN memories f ON f.id=s.memory_id WHERE role=? AND topic=? AND fact=?""",
                        (role, topic, fact)).fetchall()
                number = db.execute("INSERT OR REPLACE INTO memories(role,topic,fact) VALUES(?,?,?)",
                                    (role, topic, fact)).lastrowid
                db.execute("INSERT INTO memory_meta(memory_id,method,status) VALUES(?,'规则','有效')",
                           (number,))
                if dialogue is not None:
                    db.executemany("INSERT INTO memory_source VALUES(?,?)",
                                   [(number, mid) for mid, in previous + [(user_id,)]])

    def forget(self, role, number):
        """禁止跨角色删除。"""
        if not self.path.exists():
            return False
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            return bool(db.execute("DELETE FROM memories WHERE role=? AND id=?", (role, number)).rowcount)
