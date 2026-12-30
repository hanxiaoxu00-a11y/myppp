"""运行 python -m scripts.judge_calibration --run --budget 2。只调用百炼评委，不连接数据库。"""
import argparse
import time
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from backend.application import rag_judge as rag
from backend.infrastructure.evaluation_meter import Meter
from backend.config import ROOT

DIGEST = "74c7b6f7b17d2ddcccbf78242916e24f301b64cff8fb1636af5fdb7608611b36"
VERSIONS = ("old", "new")


def bank():
    """校验先于评分固定的样本和预期标签。"""
    raw = Path(__file__).with_suffix(".json").read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError("题库变更，请先复核版本")
    return json.loads(raw)


def grade(meter, item, version, trial):
    """保持三轮同序，末轮反转，期望标签不传入评委。"""
    row = {key:item[key] for key in ("question","rubric","kind","answers")}
    row["target"] = row["kind"] in ("事实", "观点")
    order = ["off","on"]
    if (item["id"] % 2 == 0) != (trial == 3):
        order.reverse()
    return rag.judge(meter, row, order, legacy=version=="old")["scores"]


def attempt(meter, item, version, trial):
    """仅重试传输异常或格式失败，保留异常次数，不因判分内容而重试。"""
    errors = []
    for _ in range(2):
        try:
            return grade(meter, item, version, trial), errors
        except (RuntimeError, ValueError, KeyError, IndexError, TypeError) as exc:
            if "预算" in str(exc):
                raise
            errors.append(dict(id=item["id"],version=version,trial=trial,error=type(exc).__name__))
    return None, errors


def metrics(cases, results, version):
    """以单条回答为单位统计首轮准确、同序三次一致、交换位置一致和稳定正确。"""
    stats = dict(n=0, first=0, consistent=0, swap=0, stable_correct=0, false_pass=0, false_fail=0)
    for item in cases:
        trials = results[str(item["id"])][version]
        for side, expected in item["expected"].items():
            values = [score[side]["pass"] for score in trials]
            stats["n"] += 1
            stats["first"] += values[0] == expected
            stats["consistent"] += len(set(values[:3])) == 1
            stats["swap"] += values[0] == values[3]
            stats["stable_correct"] += all(v == expected for v in values)
            stats["false_pass"] += values[0] and not expected
            stats["false_fail"] += not values[0] and expected
    return stats


def run(budget):
    """四个工作线程各自限额，交替评估两版并分批落盘。"""
    cases = bank()
    meters = [Meter(budget/4) for _ in range(4)]
    path = ROOT / "storage" / datetime.now().strftime("judge-calibration-%Y%m%d-%H%M%S.json")
    path.parent.mkdir(exist_ok=True)
    path.touch(exist_ok=False)
    print(path, flush=True)
    results = {str(i["id"]):{v:[] for v in VERSIONS} for i in cases}
    report = dict(bank=DIGEST, model="qwen-plus", old=[rag.FACT_PROMPT,rag.JUDGE_PROMPT],
                  new=[rag.FORMAT,rag.CLASS_RULES], results=results, errors=[])
    def save():
        """汇总费用与完成进度。"""
        report["calls"] = [c for m in meters for c in m.calls]
        report["yuan"] = sum(c["yuan"] for c in report["calls"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
        for retry in range(5):
            try:
                tmp.replace(path)
                break
            except PermissionError:
                if retry == 4:
                    raise
                time.sleep(.05 * (retry+1))
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for trial in range(4):
                for start in range(0,len(cases),2):
                    batch = []
                    for item in cases[start:start+2]:
                        for ver in (VERSIONS if trial%2==0 else VERSIONS[::-1]):
                            batch.append((results[str(item["id"])][ver],
                                          pool.submit(attempt,meters[len(batch)],item,ver,trial)))
                    for target, task in batch:
                        value, errors = task.result()
                        report["errors"].extend(errors)
                        target.append(value)
                    save()
                    print(len(report["calls"]),round(report["yuan"],5),flush=True)
        complete = [i for i in cases if all(all(v) for v in results[str(i["id"])].values())]
        for key in ("all","dev","holdout",*rag.CLASS_RULES):
            subset=[i for i in complete if key in ("all", i["kind"], i["split"])]
            report.setdefault("summary",{})[key]={v:metrics(subset,results,v) for v in VERSIONS}
    finally:
        save()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",action="store_true")
    parser.add_argument("--budget",type=float)
    args=parser.parse_args()
    if args.run:
        if not args.budget or not 0 < args.budget <= 2:
            parser.error("请设置 0 至 2 元的正数预算")
        run(args.budget)
    else:
        print(len(bank()),"组，默认不发起网络请求")
