"""用 FFmpeg/ffprobe 提取 XHS 视频中的内嵌字幕轨（软字幕）。

无法处理硬字幕或纯画面字幕；无字幕轨时记入失败列表。
输出目录：data/talk/xhs_video/srt/；报告：data/talk/xhs_video/extract_report.json
入口：python -B -m scripts.extract_xhs_subs
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from backend.config import ROOT

VIDEO_DIR = ROOT / "data" / "XHS_data" / "video"
OUT_BASE = ROOT / "data" / "talk" / "xhs_video"
SRT_DIR = OUT_BASE / "srt"
REPORT = OUT_BASE / "extract_report.json"
FFPROBE = "ffprobe"
FFMPEG = "ffmpeg"


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def subtitle_streams(path: Path) -> list[dict]:
    proc = _run(
        [
            FFPROBE,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_streams",
            "-select_streams",
            "s",
            str(path),
        ]
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"ffprobe failed: {path.name}")
    data = json.loads(proc.stdout or "{}")
    return list(data.get("streams") or [])


def extract_stream(video: Path, stream_index: int, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = _run(
        [
            FFMPEG,
            "-y",
            "-i",
            str(video),
            "-map",
            f"0:{stream_index}",
            "-c",
            "copy",
            str(dest),
        ]
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"ffmpeg failed: {video.name}")


def main() -> None:
    if not VIDEO_DIR.is_dir():
        raise FileNotFoundError(VIDEO_DIR)
    SRT_DIR.mkdir(parents=True, exist_ok=True)

    extracted: list[dict] = []
    failed: list[dict] = []

    for video in sorted(VIDEO_DIR.glob("*.mp4")):
        try:
            streams = subtitle_streams(video)
        except RuntimeError as exc:
            failed.append({"file": video.name, "reason": str(exc)})
            continue
        if not streams:
            failed.append(
                {
                    "file": video.name,
                    "reason": "无内嵌字幕轨（FFmpeg 无法从画面或音轨生成字幕，需 VSE/Whisper）",
                }
            )
            continue
        for i, st in enumerate(streams):
            idx = st.get("index")
            if idx is None:
                continue
            ext = ".srt"
            codec = (st.get("codec_name") or "").lower()
            if codec in {"ass", "ssa"}:
                ext = ".ass"
            elif codec in {"mov_text", "webvtt"}:
                ext = ".srt"
            suffix = f"_{i}" if len(streams) > 1 else ""
            dest = SRT_DIR / f"{video.stem}{suffix}{ext}"
            extract_stream(video, int(idx), dest)
            extracted.append(
                {
                    "file": video.name,
                    "stream_index": idx,
                    "codec": codec,
                    "output": str(dest.relative_to(ROOT)).replace("\\", "/"),
                }
            )

    report = {
        "video_dir": str(VIDEO_DIR.relative_to(ROOT)).replace("\\", "/"),
        "output_dir": str(SRT_DIR.relative_to(ROOT)).replace("\\", "/"),
        "total_videos": len(list(VIDEO_DIR.glob("*.mp4"))),
        "extracted_count": len(extracted),
        "failed_count": len(failed),
        "extracted": extracted,
        "failed": failed,
    }
    OUT_BASE.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"视频 {report['total_videos']} 个，提取成功 {report['extracted_count']}，"
        f"无法提取 {report['failed_count']}；报告 {REPORT.relative_to(ROOT)}",
        flush=True,
    )


if __name__ == "__main__":
    main()