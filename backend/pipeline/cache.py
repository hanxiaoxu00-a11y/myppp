"""按输入内容定位已审核的切片。缓存只在显式离线构建时写入，不保存向量或密钥。"""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from backend.config import ROOT


class Manifest:
    """以输入内容和切片规则版本为键，成功生成整份快照后原子替换清单。"""

    def __init__(self, name, folder=ROOT / "storage" / "manifests"):
        """加载上次完整构建的结果，清单缺失时延迟创建。"""
        self.path = folder / (name + ".json")
        self.previous = json.loads(self.path.read_text(encoding="utf8")) if self.path.exists() else {}
        self.current = {}

    def reuse(self, source, produce):
        """传入延迟计算函数，命中时不调用切片器。"""
        key = hashlib.sha256(json.dumps(source, ensure_ascii=False).encode()).hexdigest()
        value = self.previous[key] if key in self.previous else produce()
        self.current[key] = value
        return value

    def commit(self):
        """避免中断留下半份清单，无变化时不写文件。"""
        if self.current == self.previous:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile("w", encoding="utf8", dir=self.path.parent, delete=False) as f:
            json.dump(self.current, f, ensure_ascii=False)
        Path(f.name).replace(self.path)
