"""离线约束：依赖方向、循环依赖、中文说明和目录导航。"""
import ast
import re
import unittest
from graphlib import TopologicalSorter
from backend.config import ROOT


class ArchitectureTests(unittest.TestCase):
    """通过静态语法树检查源码，无需运行构建和外部服务。"""

    def test_boundaries(self):
        """脚本不能互相引用，应用层不直接连接基础设施，内部模块保持无环。"""
        graph = TopologicalSorter()
        for folder in ("backend", "scripts"):
            for path in (ROOT / folder).rglob("*.py"):
                module = ".".join(path.relative_to(ROOT).with_suffix("").parts)
                for n in ast.walk(ast.parse(path.read_bytes())):
                    if not isinstance(n, (ast.Import, ast.ImportFrom)):
                        continue
                    for alias in n.names:
                        target = alias.name if isinstance(n, ast.Import) else n.module
                        if target == "backend":
                            target += "." + alias.name
                        self.assertFalse(target.startswith("scripts"), (module, target))
                        if module.startswith(("backend.application.", "backend.domain.")):
                            self.assertFalse(target.startswith(("backend.infrastructure", "backend.pipeline",
                                                               "backend.style_store", "pymilvus", "sqlite3",
                                                               "http.client", "dotenv")), (module, target))
                        graph.add(module, target)
        list(graph.static_order())

    def test_documentation(self):
        """源码、类、方法及函数都有中文说明，每级工程目录都可查阅 README。"""
        for folder in ("backend", "scripts", "tests", "config", "frontend", "infra", "prompts"):
            root = ROOT / folder
            for path in [root, *root.rglob("*")]:
                if "__pycache__" in path.parts:
                    continue
                if path.is_dir():
                    self.assertTrue((path / "README.md").is_file(), path)
                elif path.suffix == ".py":
                    for node in ast.walk(ast.parse(path.read_bytes())):
                        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                            self.assertRegex(ast.get_docstring(node) or "", "[一-鿿]", (path, getattr(node, "name", "")))
