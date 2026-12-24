"""兼容命令行和原调用方，业务实现见 backend.pipeline.dataset。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.pipeline.dataset import main, parse_day, read_records, prepare, classify, extract_time, reports

if __name__ == "__main__":
    main()
