"""命令行入口：扫描图片并刷新相册索引，既有人工状态按内容 ID 保留。"""
from backend.pipeline.photos import main, scan

if __name__ == "__main__":
    main()
