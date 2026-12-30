"""命令行入口：提取 XHS 视频内嵌软字幕到 data/talk/xhs_video/。"""
from backend.pipeline.xhs_subs import main

if __name__ == "__main__":
    main()