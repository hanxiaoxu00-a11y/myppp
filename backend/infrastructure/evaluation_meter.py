"""评测接口预算与用量记录。"""
import json
from backend.infrastructure import ai

# 人民币/百万 token。DeepSeek Flash 采用高峰未命中上界，日期变化后需复核。
PRICES = {"deepseek-flash": (2, 8),
          "qwen-plus": (.8, 2), "text-embedding-v4": (.5, 0)}


class Meter:
    """用请求字节数和输出上限保守预检，按返回的用量记账。"""

    def __init__(self, budget):
        """创建本次试验独立账本。"""
        self.budget = budget
        self.calls = []

    def call(self, endpoint, **params):
        """每次请求前检查预算，异常直接中止，不做跨模型重试。"""
        model = params["model"]
        a, b = PRICES[model]
        size = len(json.dumps(params, ensure_ascii=False).encode()) + 256
        upper = (size*a + params.get("max_tokens", 0)*b)/1e6
        if size > 120000 or sum(x["yuan"] for x in self.calls) + upper > self.budget:
            raise RuntimeError("请求超出估算预算或价格档位")
        result = ai.request(endpoint, **params)
        usage = result["usage"]
        n = usage["prompt_tokens"] if "prompt_tokens" in usage else usage["total_tokens"]
        m = usage.get("completion_tokens", 0)
        self.calls.append(dict(model=model, returned=result.get("model"), input=n, output=m,
                               cached=usage.get("prompt_cache_hit_tokens", 0), yuan=(a*n+b*m)/1e6))
        return result
