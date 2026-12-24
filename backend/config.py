"""项目路径与 YAML 配置。只读普通参数，密钥由实际请求按需获取。"""
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {"official": "蒲熠星", "memory_box": "啊噗的记忆盒子"}


class UniqueLoader(yaml.SafeLoader):
    """重复键容易让角色选择被静默覆盖，因此在解析时拒绝。"""

    def construct_mapping(self, node, deep=False):
        """逐层检查每个映射中的键。"""
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError(f"YAML 存在重复键，检查第 {node.start_mark.line + 1} 行附近")
        return result


def load(name):
    """从项目配置目录读取指定文件，禁止构造任意 Python 对象。"""
    return yaml.load((ROOT / "config" / name).read_text(encoding="utf8"), Loader=UniqueLoader)


SETTINGS = load("settings.yaml")
MODELS = load("models.yaml")
if not isinstance(MODELS, dict) or not all(isinstance(MODELS.get(k), dict)
                                          for k in ("models", "roles", "providers", "embedding")):
    raise ValueError("models.yaml 应包含 models、roles、providers 和 embedding 映射")
if MODELS.get("default_model") not in MODELS["models"]:
    raise ValueError("default_model 必须引用已注册的模型别名")
HISTORY_TURNS = SETTINGS["history_turns"]
if type(HISTORY_TURNS) is not int or HISTORY_TURNS < 1:
    raise ValueError("history_turns 必须是正整数")
if not isinstance(SETTINGS.get("conversation"), dict) or not all(
    isinstance(value, str) for value in SETTINGS["conversation"].values()
):
    raise ValueError("settings.yaml 的 conversation 应为交流偏好到文字说明的映射")
