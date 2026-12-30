"""旧版只读预览，不用于新版社交集合导入。"""
import argparse
from datetime import date
import json
from backend.pipeline.xhs import BASE, preview


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dates", nargs="+", type=date.fromisoformat)
    for day in dict.fromkeys(parser.parse_args().dates):
        paths = sorted((BASE / day.strftime("%Y-%m")).glob(f"{day} *.md"))
        if not paths:
            parser.error(f"{day} 没有找到笔记")
        for path in paths:
            print(json.dumps(preview(path), ensure_ascii=False))
