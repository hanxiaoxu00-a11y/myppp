"""单机人格校准库。题目原文固定，每次判断独立追加。"""
import json
import sqlite3
from contextlib import contextmanager


@contextmanager
def feedback_db(root):
    """仅显式标记或运行校准时打开，不接触聊天记忆库。"""
    path = root / "storage" / "persona_feedback.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    try:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS marks(
                id INTEGER PRIMARY KEY, context TEXT NOT NULL,
                created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS questions(
                id INTEGER PRIMARY KEY, scene TEXT NOT NULL, options TEXT NOT NULL,
                mark_id INTEGER UNIQUE REFERENCES marks(id), created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS attempts(
                id INTEGER PRIMARY KEY, question_id INTEGER NOT NULL REFERENCES questions(id),
                shown TEXT NOT NULL, rejected TEXT NOT NULL, status TEXT NOT NULL,
                note TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE INDEX IF NOT EXISTS by_question ON attempts(question_id);
        """)
        yield db
    finally:
        db.close()


def mark_reply(root, history):
    """留存最近一轮及其前一轮，不保存系统提示和引用资料。"""
    with feedback_db(root) as db, db:
        return db.execute("INSERT INTO marks(context) VALUES(?)",
                          (json.dumps(history[-4:], ensure_ascii=False),)).lastrowid


def save_question(db, scene, options, mark_id=None):
    """选项原始数组下标为固定身份，标记原答始终在原始下标零。"""
    with db:
        return db.execute("INSERT INTO questions(scene,options,mark_id) VALUES(?,?,?)",
                          (scene, json.dumps(options, ensure_ascii=False), mark_id)).lastrowid


def record(db, qid, order, rejected, status, note):
    """每题立即提交，保留展示次序，跳过与全部接受分开。"""
    with db:
        db.execute("INSERT INTO attempts(question_id,shown,rejected,status,note) VALUES(?,?,?,?,?)",
                   (qid, json.dumps(order), json.dumps(rejected), status, note))
