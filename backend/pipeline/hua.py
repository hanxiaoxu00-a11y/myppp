"""花前一栗存档的一次性清洗工具：按人工审核清单裁剪或删除指定微博，默认只预览。

入口：python -B scripts/clean_hua.py 预览；追加 --apply 才写文件（仅 Windows）。
审核动作与抽句规则在 scripts/hua_review.json。
流程：plan() 核对源档案摘要并按清单生成新正文 → apply() 在 datasets/hua_profile/ 写审计和原始备份、
修改源 Markdown、把不再被引用的图片移入回收站。清单 stamp 不匹配会拒绝执行，不可重复应用旧清单。
"""
import argparse
import ctypes
import hashlib
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from backend.config import ROOT
BASE = ROOT / "data/weibo_data/花前一栗"
OUT = ROOT / "datasets/hua_profile"
RULES = ROOT / "scripts/hua_review.json"
HEAD = re.compile(rb"(?m)^### \d\d:\d\d:\d\d[ \t]*\r?$")
IMAGE = re.compile(r"!\[img\]\((img/[\d_-]+\.(?:jpg|gif))\)")
ID = re.compile(rb"<!-- weibo_id: (\d+) -->")
# 仅截取已核对的混合段落；右边界本身不留。
TRIM = {
    "4204812062628231": ("还有一回，和蒲熠星", None),
    "4293002077609579": ("@蒲熠星", None),
    "4443691458713435": ("蒲熠星也是个完全不social的人", "，这两人"),
    "4501729741177297": ("大概过了四五年，蒲老师", None),
    "4443361592894212": ("我想起那个晚上", "此时刚沉浸"),
}


def trim(uid, block):
    """按审核规则裁剪单条存档并保留必要标记。"""
    if uid not in TRIM:
        return block
    start, end = TRIM[uid]
    raw = block.decode()
    text = body(block)
    if "\r\n" in raw:
        text = text.replace("\n","\r\n")
    assert raw.count(text)==1
    cut = text[text.index(start):text.index(end) if end else None].strip()
    return raw.replace(text,cut,1).encode()


def check(p):
    """校验待处理文件仍位于允许的源目录。"""
    if p.resolve() != p or not p.is_relative_to(BASE) or not p.is_file():
        raise ValueError(f"不允许访问 {p}")
    return p


def split_day(data):
    """按时间标题和微博编号拆分原始字节。"""
    heads = list(HEAD.finditer(data))
    if not heads or len(heads) != len(ID.findall(data)):
        raise ValueError("日存档格式异常")
    blocks = {}
    for i, m in enumerate(heads):
        block = data[m.start():heads[i+1].start() if i+1 < len(heads) else len(data)]
        uid, = ID.findall(block)
        if uid.decode() in blocks:
            raise ValueError("重复 ID")
        blocks[uid.decode()] = block
    return data[:heads[0].start()], blocks


def body(block):
    """提取供样本核对的正文。"""
    return re.sub(r"(?m)^!.*?\]\(img/.*|^---\s*$|^<!--.*|^\[网页链接\].*",
                  "", block.decode().replace("\r\n","\n").split("\n",1)[1]).strip()


def plan():
    """只读计算审核决定对应的内容变化与图片清单。"""
    rules = json.loads(RULES.read_text(encoding="utf8"))
    actions = rules["actions"]
    days = sorted(BASE.glob("????-??/????-??-??.md"))
    old = {p:check(p).read_bytes() for p in days}
    if hashlib.sha256(b"".join(old.values())).hexdigest() != rules["stamp"]:
        raise ValueError("源档案已变更或已完成清理，禁止重复应用旧清单")
    new, rows, samples = {}, [], []
    owners = defaultdict(set)
    for p, data in old.items():
        header, blocks = split_day(data)
        saved = []
        for uid, block in blocks.items():
            mode = actions[uid]
            links = IMAGE.findall(block.decode())
            if len(links) != block.count(b"![img]"):
                raise ValueError(p)
            for name in links:
                owners[check(p.parent/name)].add(uid)
            item = dict(id=uid, date=p.stem, file=p.relative_to(BASE).as_posix(),
                        action=mode, images=len(links))
            rows.append(item)
            if mode == "delete":
                continue
            saved.append(trim(uid,block))
            if mode == "sample":
                tag, spans = rules["samples"][uid]
                t = body(block)
                lines = [t[a:b] for a,b in spans]
                if not all(lines):
                    raise ValueError(uid)
                samples.append(dict(**item, type="第三方转述，未经独立核实",
                                    pattern=tag, reported_lines=lines))
        new[p] = header+b"".join(saved) if saved else b""
    if len(rows) != len(actions) or {r["id"] for r in rows} != set(actions):
        raise ValueError("记录与清单不一致")
    # 备份和历史版本引用的图片也保留。
    protected = set()
    for p in BASE.rglob("*"):
        if p in old or not p.is_file() or not (p.suffix==".md" or ".md.bak." in p.name):
            continue
        protected.update(Path(x).name for x in IMAGE.findall(check(p).read_text(encoding="utf8")))
    images = sorted(p for p,ids in owners.items() if p.name not in protected
                    and all(actions[uid]=="delete" for uid in ids))
    changed = {p:data for p,data in old.items() if data!=new[p]}
    return rows, samples, changed, new, images


def recycle(images):
    """逐项校验文件后使用 Windows 回收站接口。"""
    if not images:
        return
    # Windows 原生回收站，禁止通配符和文件夹。
    from ctypes import wintypes as W
    class FileOp(ctypes.Structure):
        """描述 Windows 文件操作接口的参数布局。"""
        _fields_ = [("hwnd", W.HWND), ("op", W.UINT), ("src", W.LPCWSTR),
                    ("dest", W.LPCWSTR), ("flags", W.WORD), ("aborted", W.BOOL),
                    ("mapping", W.LPVOID), ("title", W.LPCWSTR)]
    paths = []
    for p in images:
        if p.parent.name!="img" or not re.fullmatch(r"[\d_-]+\.(jpg|gif)", p.name):
            raise ValueError(p)
        paths.append(str(check(p)))
    buf = ctypes.create_unicode_buffer("\0".join(paths)+"\0\0")
    op = FileOp(None,3,ctypes.cast(buf,W.LPCWSTR),None,0x0040|0x0010|0x0004|0x0400)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) or op.aborted:
        raise OSError("回收操作未完成，请核对清单")


def apply(rows, samples, changed, new, images):
    """先写审计和备份并核验，再执行已确认的清洗计划。"""
    if os.name!="nt" or OUT.resolve()!=OUT:
        raise RuntimeError("请在原 Windows 工作区运行")
    OUT.mkdir(exist_ok=False)
    def save(name, items):
        """独占创建逐条记录的审计文件。"""
        with (OUT/name).open("x",encoding="utf8") as f:
            for row in items:
                print(json.dumps(row,ensure_ascii=False),file=f)
    save("samples.jsonl", samples)
    save("audit.jsonl", rows)
    save("review.jsonl", [r for r in rows if r["action"] not in ("delete","sample")])
    save("removed_images.jsonl",[dict(file=p.relative_to(BASE).as_posix(),
         size=p.stat().st_size) for p in images])
    backup = OUT/"original_markdown.zip"
    with ZipFile(backup,"x",ZIP_DEFLATED) as z:
        for p,raw in changed.items():
            z.writestr(p.relative_to(BASE).as_posix(),raw)
    with ZipFile(backup) as z:
        for p,raw in changed.items():
            if z.read(p.relative_to(BASE).as_posix())!=raw or check(p).read_bytes()!=raw:
                raise RuntimeError("备份验证失败或原始文件被改动")
    for p,raw in changed.items():
        if check(p).read_bytes()!=raw:
            raise RuntimeError(f"源文件已变化 {p}")
        if new[p]:
            tmp=p.with_suffix(".md.hua-tmp")
            with tmp.open("xb") as f:
                f.write(new[p])
            tmp.replace(p)
        else:
            p.unlink()
    for p,data in new.items():
        if (p.read_bytes() if p.exists() else b"")!=data:
            raise RuntimeError("清洗后正文核验失败")
    recycle(images)
    if any(p.exists() for p in images):
        raise RuntimeError("部分图片仍在原位置")
    print("清洗完成，已核对保留正文及图片移除结果")


def main():
    """花前一栗存档的一次性清洗工具：按人工审核清单裁剪或删除指定微博，默认只预览。"""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args=parser.parse_args()
    rows,samples,changed,new,images=plan()
    print(Counter(r["action"] for r in rows))
    print("整篇移除",sum(not x for x in new.values()),"变动文件",len(changed),
          "移除图片",len(images),"字节",sum(p.stat().st_size for p in images))
    if args.apply:
        apply(rows,samples,changed,new,images)
