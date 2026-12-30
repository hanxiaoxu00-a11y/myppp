"""本地语音转写，默认只补充没有 OCR 文档的视频，独立保存时间轴。"""
import argparse
from pathlib import Path
import sys

from faster_whisper import WhisperModel

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "data/XHS_data/蒲熠星"
OUT = ROOT / "data/talk/xhs_video/asr"


def stamp(seconds):
    """把语音分段秒数转换为 SRT 时间。"""
    total, ms = divmod(round(seconds*1000), 1000)
    mins, sec = divmod(total, 60)
    return f"{mins//60:02}:{mins%60:02}:{sec:02},{ms:03}"


def main():
    """仅使用已安装的本地模型，不覆盖已提取的字幕。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=Path(sys.prefix)/"small")
    parser.add_argument("--all", action="store_true", help="包含已有 OCR 文档的视频")
    parser.add_argument("--limit", type=int, help="限制本次处理数量")
    args = parser.parse_args()
    pairs = []
    for video in sorted(BASE.rglob("video/*.mp4")):
        dest = OUT / video.relative_to(BASE).with_suffix(".asr.srt")
        if dest.exists() or (not args.all and video.with_suffix(".md").exists()):
            continue
        pairs.append((video, dest))
    pairs = pairs[:args.limit]
    print("待转写", len(pairs), flush=True)
    if not pairs:
        return
    model = WhisperModel(str(args.model), device="cpu", compute_type="int8", local_files_only=True)
    for video, dest in pairs:
        try:
            segments, info = model.transcribe(str(video), language="zh", vad_filter=True,
                                           initial_prompt="蒲熠星，小红书，入驻，密室，剧本杀，直男，瓜蛋。",
                                           condition_on_previous_text=False, beam_size=3)
            rows = [s for s in segments if s.text.strip() and min(info.duration, s.end) > s.start
                    and not s.text.strip().lower().startswith(("字幕by", "字幕组"))]
            if rows:
                dest.parent.mkdir(parents=True, exist_ok=True)
                content = "".join(f"{i}\n{stamp(s.start)} --> {stamp(min(info.duration, s.end))}\n{s.text.strip()}\n\n"
                                  for i, s in enumerate(rows, 1))
                with dest.open("x", encoding="utf8") as f:
                    f.write(content)
            print(video.name, len(rows), "段", flush=True)
        except (OSError, RuntimeError, ValueError) as exc:
            print(video.name, "转写失败", exc, flush=True)


if __name__ == "__main__":
    main()
