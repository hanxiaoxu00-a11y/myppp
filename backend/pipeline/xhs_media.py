"""从小红书本地媒体文件名提取帖子清单，去重后写入 data/XHS_data/posts.json。

输入：data/XHS_data/photo、video 下一层媒体文件；命名约定为
  YYYY-MM-DD_HH.MM.SS_用户_标题[_序号].扩展名
输出：仅含 创建时间（日期）、user、正文 的 JSON 数组；同一帖子多图只保留一条。
入口：python -B -m scripts.list_xhs_media
"""
import json
import re
from pathlib import Path

from backend.config import ROOT

XHS = ROOT / "data" / "XHS_data"
OUT = XHS / "posts.json"
MEDIA_DIRS = ("photo", "video")
POST_INDEX = re.compile(r"_\d+$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_filename(name: str) -> tuple[str, str, str] | None:
    """从文件名解析日期、用户、标题；无法识别时返回 None。"""
    stem = POST_INDEX.sub("", Path(name).stem)
    parts = stem.split("_", 3)
    if len(parts) != 4:
        return None
    date, _time, user, title = parts
    if not DATE.fullmatch(date):
        return None
    return date, user, title


def collect_posts() -> list[dict[str, str]]:
    """扫描 photo/video，按（日期、用户、正文）去重并排序。"""
    seen: set[tuple[str, str, str]] = set()
    rows: list[dict[str, str]] = []
    fails: list[str] = []
    for media in MEDIA_DIRS:
        folder = XHS / media
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if not path.is_file():
                continue
            parsed = parse_filename(path.name)
            if parsed is None:
                fails.append(path.name)
                continue
            date, user, title = parsed
            key = (date, user, title)
            if key in seen:
                continue
            seen.add(key)
            rows.append({"创建时间": date, "user": user, "正文": title})
    if fails:
        raise ValueError("无法解析的文件名:\n" + "\n".join(fails))
    rows.sort(key=lambda r: (r["创建时间"], r["正文"]))
    return rows


def main() -> None:
    posts = collect_posts()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(posts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"写入 {OUT.relative_to(ROOT)}，共 {len(posts)} 条（已去重）", flush=True)


if __name__ == "__main__":
    main()