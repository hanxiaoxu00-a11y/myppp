"""兼容命令行和原调用方，业务实现见 backend.pipeline.knowledge。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.pipeline.knowledge import build, chunks, approve

if __name__ == "__main__":
    build()
