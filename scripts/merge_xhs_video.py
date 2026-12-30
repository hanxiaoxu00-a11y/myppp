"""离线合并视频字幕，保留原句、时间轴和待复核项，不自动导入人格库。"""
import argparse
import bisect
import hashlib
import json
import re
from collections import Counter
from difflib import SequenceMatcher

from backend.pipeline.xhs_video import BASE, OUT, videos, parse_srt, write

DEST = OUT.parent / "merged"
ASR = OUT.parent / "asr"

# 只改本轮核对过的指定语音片段，保留原始识别文本。
FIXES = {
    "626152": {2: ("严读计划", "研读计划"), 4: ("更原著", "跟原著"),
               10: ("改变成影视化", "改编成影视化"),
               66: ("有援助打底的东方快速摩沙案", "有原著打底的《东方快车谋杀案》")},
    "62629a": {1: ("《尼洛河》上的采案", "《尼罗河上的惨案》"),
               96: ("尼罗河上的残案", "《尼罗河上的惨案》")},
    "62b5b6": {2: ("阿普也遭遇过学习的专业费物节", "阿蒲也遭遇过学习的专业被误解"),
               3: ("南京大学上学院", "南京大学商学院"), 8: ("阿普学长,志愿见义", "阿蒲学长,志愿建议")},
    "646d6f": {1: ("唱青 品牌大使 胡毅兴", "畅轻 品牌大使 蒲熠星"), 2: ("唱青", "畅轻")},
}


def review(video, rows):
    """单源文本初筛，疑似推广、音乐和识别噪声不作为本人语料。"""
    key = video.stem[:6]
    for r in rows:
        if r["source"] == "疑似误识":
            r["role"] = "疑似噪声"
        elif key == "646d6f":
            r["role"] = "品牌宣传"
        elif key in {"607430","68033a","68a08f"}:
            r["role"] = "疑似配乐"
        elif key in {"5fef25","606da1"} and r["voice"] and r["voice"]["index"] == 1:
            r["role"] = "本人自我介绍"
        if r["voice"] and not r["screen"]:
            change = FIXES.get(key, {}).get(r["voice"]["index"])
            if change and change[0] in r["text"]:
                r["text"] = r["text"].replace(*change)
                r["revision"] = "上下文推定，待听校"
        if r["source"] == "双源差异" or r["role"] != "待核实":
            r["needs_review"] = True


def ms(t):
    """统一毫秒时间轴。"""
    h, m, s, frac = map(int, re.split("[:,.]", t))
    return ((h*60+m)*60+s)*1000+frac


def normal(text):
    """仅为比较去掉标点，原句仍保留。"""
    return re.sub(r"[\W_]", "", text).lower()


def sources(video):
    """读取已校对 OCR 和原始 ASR，不覆盖人工修改。"""
    rel = video.relative_to(BASE)
    cache = OUT / rel.parent / (video.name+".json")
    srt = ASR / rel.with_suffix(".asr.srt")
    ocr, asr = [], []
    if cache.exists():
        d = json.loads(cache.read_text(encoding="utf8"))
        md = video.with_suffix(".md").read_text(encoding="utf-8-sig")
        if hashlib.sha256(md.encode()).hexdigest() != d["markdown"]:
            raise ValueError("原 Markdown 已修改")
        for i, (a,b,t) in enumerate(d["rows"],1):
            ocr.append(dict(start=a, end=b, text=d["edits"].get(str(i), t),
                            index=i, pending=str(i) in d["pending"]))
    if srt.exists():
        rows, bad = parse_srt(srt.read_text(encoding="utf-8-sig"))
        if bad:
            raise ValueError("SRT 时间轴异常")
        asr = [dict(start=a, end=b, text=t, index=i) for i,(a,b,t) in enumerate(rows,1)]
    return ocr, asr


def align(ocr, asr):
    """按重叠时间及相似度将短画面字幕归到语音段，未匹配项独立保存。"""
    starts = [ms(x["start"]) for x in asr]
    groups = [(x, []) for x in asr]
    extra = []
    for row in ocr:
        a, b = ms(row["start"]), ms(row["end"])
        best, pos = 0, None
        for j in range(max(0, bisect.bisect_left(starts, a-800)-1), bisect.bisect_right(starts, b+800)):
            x = asr[j]
            overlap = min(b,ms(x["end"]))-max(a,starts[j])
            if overlap < -800:
                continue
            src, ref = normal(row["text"]), normal(x["text"])
            ratio = 1 if len(src)>=3 and src in ref else SequenceMatcher(None,src,ref).ratio()
            share = overlap/max(1,b-a)
            if share < .25 and ratio < .72:
                continue
            score = .6*max(0, share)+.4*ratio
            if score > best:
                best, pos = score, j
        if pos is None:
            extra.append((None,[row]))
        else:
            groups[pos][1].append(row)
    result = []
    for voice, screen in groups+extra:
        rows = screen+([voice] if voice else [])
        a = voice["text"] if voice else ""
        o = " ".join(x["text"] for x in screen)
        label = "仅语音" if voice else "仅画面"
        if voice and screen:
            label = "双源一致" if normal(a) and normal(a)==normal(o) else "双源差异"
        draft = a or o
        if voice and re.search(r"字幕(?:製作|制作|组|by)|优优独播|请.*订阅.*打赏|^(?:蒲熠星|小红书)[，。！ ]*$",a,re.I):
            draft = o
            label = "疑似误识"
        result.append(dict(start=min((x["start"] for x in rows),key=ms),
                           end=max((x["end"] for x in rows),key=ms),
                           source=label, voice=voice, screen=screen, text=draft, role="待核实"))
    result.sort(key=lambda r:ms(r["start"]))
    if sorted(x["index"] for r in result for x in r["screen"]) != list(range(1,len(ocr)+1)):
        raise ValueError("画面字幕遗漏或重复")
    if [r["voice"]["index"] for r in sorted(result,key=lambda r:r["voice"]["index"] if r["voice"] else 0)
            if r["voice"]] != list(range(1,len(asr)+1)):
        raise ValueError("语音字幕遗漏或重复")
    return result


def render(video, rows):
    """在正文旁保留有差异的候选，避免将未核实的对白归给本人。"""
    lines = ["# "+video.stem, "", "视频字幕合并稿，未经人工确认，不作为本人原话。", ""]
    for i,r in enumerate(rows,1):
        hint = " · "+r["revision"] if "revision" in r else ""
        lines.append(f"- {i}. {r['start']} → {r['end']} 【{r['source']} · {r['role']}{hint}】 {r['text'] or '待核对'}")
        a = r["voice"]["text"] if r["voice"] else ""
        o = " ".join(x["text"] for x in r["screen"])
        for name, value in (("语音",a),("画面",o)):
            if value and value != r["text"] and (r["source"]!="双源一致" or normal(value)!=normal(r["text"])):
                lines.append(f"  - {name}原句　{value}")
    return "\n".join(lines)+"\n"


def main():
    """按视频单独落盘，输出全部视频的核对清单。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    report, counts = [], Counter()
    for v in videos(BASE):
        rel = v.relative_to(BASE)
        ocr, asr = sources(v)
        rows = align(ocr, asr)
        review(v, rows)
        item = dict(file=rel.as_posix(),ocr=len(ocr),asr=len(asr),merged=len(rows))
        report.append(item)
        if not rows:
            continue
        counts.update(r["source"] for r in rows)
        target = DEST / "review" / rel
        for suffix,content in ((".md",render(v,rows)),(".json", json.dumps(rows,ensure_ascii=False,indent=2))):
            path = target.with_suffix(suffix)
            if path.exists() and path.read_text(encoding="utf8")!=content:
                raise ValueError(f"已有不同内容，未覆盖 {path}")
            if not path.exists():
                write(path,content)
    write(DEST/"local_report.json",json.dumps(report,ensure_ascii=False,indent=2))
    print(len(report),sum(bool(x["merged"]) for x in report),counts)


if __name__ == "__main__":
    main()
