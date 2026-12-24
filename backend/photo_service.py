"""相册选片数据层：本地图片库的建表、路径校验、可用性检查和试抽逻辑。

用途：
- init：在 SQLite 中建 photos（人工状态）、files（路径与内容哈希）、links（图片与微博的关联）、
  photo_send_history（发送历史）四张表；
- safe_file / available：只允许播放微博存档目录内的图片，并核对文件大小、修改时间与索引一致；
- send_photo：只从“保留/收藏”中抽取，优先最久未抽中的图片，并记录发送历史。

被谁用：scripts/build_photo_index.py 用它建库；backend/photo_api.py 用它读库和试抽。
以文件内容 SHA-256 去重，同一张图的不同副本共享图片 ID，但保留各自的帖子关联。
"""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from backend.config import ROOT, SOURCES
DB = ROOT / "storage/myppp.db"
FOLDERS = tuple(SOURCES.values())
MEDIA = ROOT / "data/weibo_data"


@contextmanager
def connect(path=DB):
    """在事务内提供 SQLite 连接，异常回滚并释放连接。"""
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init(db):
    """建立缺失的相册表及索引，保留已有状态。"""
    db.executescript("""
    CREATE TABLE IF NOT EXISTS photos(
      id TEXT PRIMARY KEY, status TEXT DEFAULT 'pending'
      CHECK(status in ('pending','keep','favorite','exclude')));
    CREATE TABLE IF NOT EXISTS files(
      path TEXT PRIMARY KEY, id TEXT, size INTEGER, mtime INTEGER);
    CREATE INDEX IF NOT EXISTS files_id ON files(id);
    CREATE TABLE IF NOT EXISTS links(path TEXT, post TEXT, caption TEXT, pos INTEGER);
    CREATE INDEX IF NOT EXISTS links_path ON links(path);
    CREATE TABLE IF NOT EXISTS photo_send_history(
      seq INTEGER PRIMARY KEY, scope TEXT, id TEXT, sent_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS history_scope ON photo_send_history(scope,seq);
    """)


def safe_file(name):
    """检查相对路径是否指向允许的媒体目录。"""
    p = (MEDIA / name).resolve()
    if (p.suffix.lower() not in {".jpg", ".jpeg", ".gif", ".png", ".webp"}
            or not any(p.is_relative_to(MEDIA / d) for d in FOLDERS)):
        raise ValueError("图片路径超出范围")
    return p


def available(db, uid):
    """核对图片路径、大小与修改时间，跳过失效副本。"""
    for row in db.execute("SELECT * FROM files WHERE id=?", (uid,)):
        try:
            p = safe_file(row["path"])
            info = p.stat()
            if (info.st_size, info.st_mtime_ns) == (row["size"], row["mtime"]):
                return p
        except (OSError, ValueError):
            continue
    return None


def send_photo(count=1, scope="chat", *, path=DB):
    """仅从已保留或收藏中抽取。返回图片 ID，由调用端展示。"""
    if not 1 <= count <= 9:
        raise ValueError("单次限 1 至 9 张")
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        candidates = db.execute("""
          WITH recent AS (SELECT id,max(seq) last FROM
            (SELECT id,seq FROM photo_send_history WHERE scope=? ORDER BY seq DESC LIMIT 20)
            GROUP BY id)
          SELECT p.id FROM photos p LEFT JOIN recent r ON p.id=r.id
          WHERE p.status IN ('keep','favorite') AND EXISTS
            (SELECT 1 FROM files f WHERE f.id=p.id)
          ORDER BY r.last ASC, random()""", (scope,))
        ids = []
        for row in candidates:
            if available(db, row[0]):
                ids.append(row[0])
                if len(ids) == count:
                    break
        db.executemany("INSERT INTO photo_send_history(scope,id) VALUES (?,?)",
                       [(scope, uid) for uid in ids])
        return ids


def list_photos(db, status, offset):
    """在同一连接上统计状态、限制偏移并查询当前图片关联的微博。"""
    source = " FROM photos p WHERE EXISTS(SELECT 1 FROM files f WHERE f.id=p.id)"
    stats = dict(db.execute("SELECT status,count(*)"+source+" GROUP BY status").fetchall())
    stats["all"] = sum(stats.values())
    offset = max(0, min(offset, stats.get(status, 0)-1))
    row = db.execute("SELECT id,status"+source+
                     " AND (?='all' OR status=?) ORDER BY p.rowid LIMIT 1 OFFSET ?",
                     (status, status, offset)).fetchone()
    item = dict(row) if row else None
    if item:
        item["posts"] = [dict(r) for r in db.execute(
            """SELECT f.path,l.post,l.caption,l.pos FROM files f LEFT JOIN links l
            ON l.path=f.path WHERE f.id=?""", (item["id"],))]
    return dict(stats=stats, item=item, offset=offset)



def mark_photo(db, uid, status):
    """按内容 ID 修改单张图片状态，事务由调用者管理。"""
    return db.execute("UPDATE photos SET status=? WHERE id=?", (status, uid)).rowcount


def replace_index(db, records, links):
    """同一事务刷新路径和关联，仅补充新图片，已有人工状态保持不变。"""
    if not records:
        raise ValueError("扫描结果为空，停止更新")
    db.execute("BEGIN IMMEDIATE")
    db.executemany("INSERT OR IGNORE INTO photos(id) VALUES (?)", [(r[1],) for r in records])
    db.execute("DELETE FROM files")
    db.execute("DELETE FROM links")
    db.executemany("INSERT INTO files VALUES(?,?,?,?)", records)
    db.executemany("INSERT INTO links VALUES(?,?,?,?)", links)
