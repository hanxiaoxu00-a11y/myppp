"""共用小红书审核和旧版预览逻辑。"""
import re

from backend.pipeline.knowledge import ROOT, approve, chunks

BASE = ROOT / "data/XHS_data/蒲熠星"
TAG = re.compile(r"#([^#\n]+?)\[话题\]#|^#([^#\s]+)#?$")


def note_paths():
    """视频旁的字幕文档不属于小红书笔记。"""
    return sorted(p for p in BASE.rglob("*.md") if "video" not in p.relative_to(BASE).parts[:-1])


def read_note(path):
    """读取标题、正文与来源并审核。"""
    header, sep, body = path.read_text(encoding="utf-8-sig").partition("\n## 正文\n")
    fields = dict(re.findall(r"^- (作者|发布时间|笔记ID|笔记链接)：(.+)$", header, re.M))
    if not sep or not header.startswith("#") or len(fields) != 4:
        raise ValueError(f"笔记结构异常：{path.name}")
    title = header.splitlines()[0][1:].strip()
    raw = title + "\n" + body
    topics = []

    def collect(match):
        """分离话题。"""
        topics.append(match[1] or match[2])
        return " "

    def clean(text):
        """清除链接和不可见字符。"""
        text = re.sub(r"[\u200b\ufeff]", "", text).replace("\xa0", " ")
        text = re.sub(r"https?://\S+", "", text)
        lines = (TAG.sub(collect, line.strip()).strip() for line in text.splitlines())
        return "\n".join(filter(None, lines))

    text = "\n\n".join(filter(None, (clean(title), clean(body))))
    result = dict(source="xhs", source_path=path.relative_to(ROOT).as_posix(),
                  note_id=fields["笔记ID"], author=fields["作者"], title=title,
                  published_at=fields["发布时间"], url=fields["笔记链接"],
                  topics=list(dict.fromkeys(topics)))
    # 已逐篇核对这三篇中的英文作品名，沿用微博的全角括号处理。
    if result["note_id"] in {"67dd226b000000001203d4e6", "67f62c71000000001c036087",
                             "67f8e933000000001a0064ef"}:
        text = text.replace("<", "＜").replace(">", "＞")
    checked = ""
    if "@有人自林中坠落【官方版】" in text:
        text = text.replace("@有人自林中坠落【官方版】", "").strip()
        checked = "已核对并移除含括号的账号提及"
    if "【魔雪奇缘世界】" in text and "@香港迪士尼乐园度假区" in text:
        text = text.replace("@香港迪士尼乐园度假区 ", "")
        checked = "已核对园区名称并移除账号提及"
    review = bool(re.search(r"[@#]", text))
    repost = "//@" in text
    if review:
        # 多词账号名需要完整移除，避免只留下后半段。
        text = text.replace("@Take it Eazin 态熠", "").replace("@LA MER海蓝之谜", "")
    text, reason = approve(dict(raw_text=raw, clean_text=text, source="xhs",
                                category="review" if review else "extended",
                                date_source="official", has_repost=repost,
                                reason="提及或话题边界待核实", weibo_id=""))
    if not text:
        return result, "", reason or "无有效文本"
    return result, text, checked or reason


def preview(path):
    """按旧版规则生成单篇预览。"""
    result, text, reason = read_note(path)
    if not text:
        return dict(result, status="待复核", reason=reason, chunks=[])
    parts = list(chunks(text))
    if "".join(parts) != text or any(not 0 < len(p) <= 420 for p in parts):
        raise ValueError(f"切片校验失败：{path.name}")
    return dict(result, status="预览", reason=reason, chunks=[
        dict(id=f"xhs_{result['note_id']}_{i}", chunk_index=i, chunk_count=len(parts), text=p)
        for i, p in enumerate(parts)
    ])
