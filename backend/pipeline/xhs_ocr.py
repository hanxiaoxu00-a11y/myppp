"""用 FFmpeg 裁剪字幕带，交给常驻的本机中文识别引擎。"""
import argparse
import json
import base64
import io
import re
import shutil
import subprocess
from pathlib import Path
from difflib import SequenceMatcher
from PIL import Image, ImageFilter, ImageChops

ROOT = Path(__file__).resolve().parents[2] / "data/XHS_data"
FF = shutil.which("ffmpeg") or r"D:\software\ffmpeg\bin\ffmpeg.exe"
# 原始画面中的起始行、高度、宽度、白字阈值（黑字不反色）
BANDS = {
    "2022-04-23_21.03.17": (918, 66, 720, 235),
    "2022-05-17_16.22.07": (608, 80, 1280, None),
    "2023-09-27_17.50.55": (622, 66, 1280, 218),
}


def timestamp(i):
    """半秒采样序号转字幕时间。"""
    m, s = divmod(i // 2, 60)
    return f"{m//60:02}:{m%60:02}:{s:02},{i%2*500:03}"


def recognize(video, engine, sample, band=None, start=None, preset=None):
    """按帧流式读取，合并连续重复行。"""
    y, h, w, threshold = band or BANDS[preset or video.name[:19]]
    cmd = [FF, "-v", "error", "-nostdin", "-threads", "2"]
    if sample:
        cmd += ["-ss", "35", "-t", "2"]
    if start is not None:
        cmd += ["-ss", str(start), "-t", "30"]
    cmd += ["-i", str(video), "-vf", f"fps=2,crop={w}:{h}:0:{y}",
            "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    rows = []
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
        i = 0
        while frame := proc.stdout.read(w*h):
            img = Image.frombytes("L", (w,h), frame)
            if threshold is None:
                # 雨林视频在直播框和全屏实景之间切换。
                if img.getpixel((20, 60)) > 212 and img.getpixel((1250, 60)) > 212:
                    img = img.crop((0, 24, w, 80))
                else:
                    img = img.crop((205, 0, 1075, 52))
                    img = img.point(lambda p: min(255, max(0, (239-p)*7)))
                    img = img.resize((1305, 78))
            if band:
                if w > 800:
                    img = img.crop((64,0,w-64,h))
                if threshold:
                    img = img.point(lambda p: min(255,max(0,(threshold-p)*6)))
                if h <= 54:
                    img = img.resize((int(img.width*1.5),int(h*1.5)))
            if not band and w == 1280 and threshold:
                # 浅色背景上的描边字幕只保留邻近暗色轮廓的亮部。
                dark = img.filter(ImageFilter.MinFilter(9)).point(lambda p: 255 if p < 110 else 0)
                img = ImageChops.darker(img, dark)
            if threshold and not band:
                img = img.point(lambda p: min(255, max(0, (threshold-p)*5)))
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "PNG", compress_level=1)
            engine.stdin.write(base64.b64encode(buf.getvalue()) + b"\n")
            engine.stdin.flush()
            line = engine.stdout.readline()
            if not line:
                raise RuntimeError("Windows OCR 进程退出")
            text = line.decode("utf8").strip().lstrip("，；、,.·'")
            if re.search(r"[一-鿿]", text) and (threshold or len(re.findall(r"[一-鿿]", text)) >= 2):
                if rows and i == rows[-1][1] and SequenceMatcher(None, rows[-1][2], text).ratio() >= .87:
                    rows[-1][1] = i+1
                else:
                    rows.append([i, i+1, text])
            i += 1
    if proc.returncode:
        raise RuntimeError(f"{video.name} 解码失败")
    return rows


def save(video, rows, srt, md, *, revise=False):
    """合并相邻近似字幕，按出现时长选取正文。"""
    from collections import Counter
    out = srt.parent
    groups = []
    for a,b,t in rows:
        if groups and groups[-1][1] == a and SequenceMatcher(None, groups[-1][2][0], t).ratio() >= .68:
            groups[-1][1] = b
            groups[-1][2].extend([t]*(b-a))
        else:
            groups.append([a,b,[t]*(b-a)])
    rows = [(a,b,Counter(texts).most_common(1)[0][0]) for a,b,texts in groups]
    out.mkdir(exist_ok=True)
    if revise or not srt.exists():
        srt.write_text("".join(f"{n}\n{timestamp(a)} --> {timestamp(b)}\n{t}\n\n"
                               for n,(a,b,t) in enumerate(rows,1)), encoding="utf8")
    if revise or not md.exists():
        md.write_text(f"# {video.stem}\n\n来源：../video/{video.name}（OCR 未校对）\n\n" +
                      "".join(f"- {timestamp(a)} {t}\n" for a,b,t in rows), encoding="utf8")


def scan(index):
    """按清单定位字幕带，保存候选结果供移动前复核。"""
    out = ROOT/'ocr'
    data = json.loads((out/'inventory.json').read_text(encoding='utf8'))
    name,w,h,d = data[index]
    video = ROOT/'video'/name
    cache = out/'review'
    cache.mkdir(exist_ok=True)
    dest = cache/(video.stem+'.json')
    if dest.exists():
        return
    # 字幕中心以 180 行预览图为基准，按原始高度换算。
    centers = [0,0,0,147,158,159,164,158,142,161,156,151,140,157,168,158,141,150,
               148,154,146,166,169,150,150,158,163,160,158,156,159,159,148,164,152,133]
    centers[29] = 89
    size = 84 if h>800 or index==29 else 54
    y = min(h-size,round(centers[index]*h/180)-size//2)//2*2
    threshold = {11:168,22:180,25:228,29:182,31:176}.get(index,234)
    ps = Path(__file__).with_name('windows_ocr.ps1')
    with subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-Command',
                           ps.read_text(encoding='utf-8-sig')],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as engine:
        rows = []
        try:
            for start in range(0,int(d+.24),30):
                part = cache/f'{index}-{start}.json'
                if not part.exists():
                    found = recognize(video,engine,False,(y,size,w,threshold),start)
                    part.write_text(json.dumps(found,ensure_ascii=False),encoding='utf8')
                rows.extend([a+2*start,b+2*start,t] for a,b,t in json.loads(part.read_text(encoding='utf8')))
        finally:
            engine.terminate()
    dest.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')
    print(index,len(rows),flush=True)


def main():
    """仅处理已校准的样本，跳过已有结果。"""
    parser = argparse.ArgumentParser()
    parser.add_argument('--batch',action='store_true',help='按已校准清单扫描其余视频')
    parser.add_argument("--sample", action="store_true", help="只预览第35秒起两秒")
    args = parser.parse_args()
    if args.batch:
        for index in range(3,36):
            scan(index)
        return
    out = ROOT / "ocr"
    ps = Path(__file__).with_name("windows_ocr.ps1")
    with subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                           ps.read_text(encoding="utf-8-sig")], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as engine:
        for video in sorted((ROOT/"video").glob("*.mp4")):
            if video.name[:19] not in BANDS:
                continue
            srt, md = [out/(video.stem+ext) for ext in (".srt", ".md")]
            if not args.sample and srt.exists() and md.exists():
                continue
            rows = recognize(video, engine, args.sample)
            print(video.name[:10], len(rows), rows[:3], flush=True)
            if args.sample:
                continue
            save(video, rows, srt, md)
        engine.stdin.close()


if __name__ == "__main__":
    main()



