"""兼容命令行和原调用方，业务实现见 backend.pipeline.hua。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.pipeline.hua import main

if __name__ == "__main__":
    main()
