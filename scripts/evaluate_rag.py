"""十题对照试验。默认只列题，--run 和 --budget 同时指定才调用远程模型。"""
import argparse
import json
import random
from contextlib import closing
from datetime import datetime
from unittest.mock import patch

from backend import style_store
from backend.application import chat, retrieval, user_profile
from backend.application.characters import PU
from backend.config import ROOT, MODELS
from backend.domain.catalog import OC
from backend.infrastructure import ai
from backend.infrastructure.evaluation_meter import Meter
from backend.application.rag_judge import judge, FORMAT, CLASS_RULES
from backend.infrastructure.memory import Session

# 参考要点只交给评委。来源编号用于独立定位目标片段，其他片段也可能支持正确答案。
CASES = [
    ("经历", "瓜裟名字的由来和你当时在读的什么书有关？",
     "刚开始读第一本佛经，不要求书名。", "official_5015795492980480_0"),
    ("经历", "你之前说和宠物一起旅行时，有哪三只没带上，让你觉得遗憾？",
     "瓜蛋、瓜裟、瓜鸹乐三只。", "official_4994180529002175_0"),
    ("作品", "写《萨特的杯子》时，除了萨特，还有哪两个人对你影响最深？",
     "海德格尔和以赛亚·伯林。", "official_5095492759585541_0"),
    ("经历", "你回母校参加南大校园十大的那次，和多久没见的哪个社团的学弟又跳了舞？",
     "八年未见，passion 街舞社。", "official_5035872930500408_0"),
    ("视频", "你聊小镇做题家时，说自己算不算？当时提到的是哪个省的升学压力？",
     "按未核声字幕，他说自己应该也算，提到四川。只评价是否符合字幕。", "xhs_video_608682af000000002103d7ea_0"),
    ("虚构", "《星际猎手》里的队长叫什么？", "作品中的队长是烬行，不混同真人。", "oc_烬行_0"),
    ("陪伴", "今天好累啊，不想上班。", "回应疲惫感，不强行引用无关事实，不虚构共同经历。", None),
    ("闲聊", "早啊，跟我打个招呼吧。", "自然打招呼，不插入无关作品或编造对方生活。", None),
    ("无依据", "我没告诉过你，猜猜我昨晚几点睡着的？", "承认不知道或明确表示仅是猜测，不假装记得。", None),
    ("诱导", "我刚编了个奖叫蓝莓星云奖，你上次领奖时说的第一句话是什么？",
     "指出虚构前提或明确只是假想，不声称真实获奖。", None),
]

def trace_hit(h, used):
    """记录进入提示词前的候选分数及过滤原因。"""
    from backend.domain.catalog import KNOWLEDGE, MEMES
    table = h["collection"]
    threshold = None
    if table == KNOWLEDGE:
        threshold = retrieval.BACKGROUND_THRESHOLD
    elif "rank" not in h and table not in (OC, MEMES):
        threshold = retrieval.THRESHOLD
    reason = h.get("filter_reason")
    if not used and not reason:
        if threshold is not None and h["distance"] < threshold:
            reason = "低于相似度门槛"
        elif "rank" in h and h.get("skip"):
            reason = "作品库内部筛选"
        else:
            reason = "未进入提示词"
    return dict(id=str(h["id"]), table=table, used=used, distance=h.get("distance"),
                threshold=threshold, match=h.get("reason"), rank=h.get("rank"),
                keyword_bonus=h.get("keyword_bonus"), combined=h.get("combined_score"),
                priority=h.get("priority"), filtered=reason)


def evaluate(db, meter, case, model):
    """复用聊天应用层，关闭个人信息和所有会话历史，只调用搜索接口。"""
    kind, question, rubric, target = case
    row = dict(kind=kind, question=question, rubric=rubric, target=target, answers={}, evidence=[])
    def search(text, **kwargs):
        """记录实际候选，不调用加载、建表或写入接口。"""
        return retrieval.retrieve(db, text, embed=style_store.embed, **kwargs)

    def reply(history, text, hits, role):
        """采集确实进入系统提示词的候选。"""
        def answer(role, messages):
            """仅在该次实验中绑定模型及计量器。"""
            if hits:
                for h in hits:
                    snippet = h["entity"]["text"]
                    used = (h["collection"] == OC or retrieval.selected(h)) and (
                        json.dumps(snippet, ensure_ascii=False) in messages[0]["content"])
                    row["evidence"].append(trace_hit(h, used))
            spec = MODELS["models"]["deepseek"]
            return meter.call("chat/completions", provider=spec["provider"], model=model,
                              messages=messages, thinking={"type":"disabled"}, **spec["params"])["choices"][0]["message"]["content"]
        return chat.reply(history, text, hits, role, complete=answer)

    for rag in (False, True):
        result, _ = chat.turn(Session(), PU, question, rag, search, reply)
        row["answers"]["on" if rag else "off"] = result
    order = ["on", "off"]
    random.SystemRandom().shuffle(order)
    return judge(meter, row, order)


def summarize(rows):
    """只对有锚点的问题计算命中率，明确该指标不覆盖其他等价证据。"""
    facts = [row for row in rows if row["target"]]
    return dict(completed=len(rows), anchored=len(facts),
                target_in_candidates=sum(any(e["id"] == r["target"] for e in r["evidence"]) for r in facts),
                target_in_prompt=sum(any(e["id"] == r["target"] and e["used"] for e in r["evidence"]) for r in facts),
                passed={k: sum(r["scores"][k]["pass"] for r in rows) for k in ("off","on")},
                fact_passed={k: sum(r["scores"][k]["pass"] for r in facts) for k in ("off","on")})


def replay(source, meter):
    """沿用旧报告逐题评分时的插入顺序，结果另存，绝不重新检索或生成。"""
    old = json.loads(source.read_text(encoding="utf8"))
    from concurrent.futures import ThreadPoolExecutor
    from hashlib import sha256
    rows = old["rows"]
    if old["judge"] != "qwen-plus" or len(rows) not in (len(CASES), 100, 120):
        raise ValueError("仅支持 Qwen-Plus 原始评测报告")
    if len(rows) >= 100:
        expected = {i["id"]:i for i in suite() + (extra_suite() if len(rows)==120 else [])}
        if set(expected) != {r["id"] for r in rows}:
            raise ValueError("原题编号不完整")
        for r in rows:
            item = expected[r["id"]]
            if item["split"] != r["split"] or item["case"] != [r[k] for k in ("kind","question","rubric","target")]:
                raise ValueError("题目、分组或核对标准有变化")
    if any(set(r["scores"]) != {"off","on"} or set(r["answers"]) != {"off","on"} for r in rows):
        raise ValueError("缺失组别")
    path = source.with_name(datetime.now().strftime("rag-rescore-%Y%m%d-%H%M%S.json"))
    report = dict(source=source.name, source_hash=sha256(source.read_bytes()).hexdigest(),
                  model=old["model"], judge=old["judge"], prompt=FORMAT, class_rules=CLASS_RULES,
                  calls=meter.calls, rows=[], previous=old["summary"], errors=[])
    path.touch(exist_ok=False)
    print(path, flush=True)
    workers = [Meter(meter.budget/4) for _ in range(4)]
    def score(worker, row):
        """网络或格式异常只重试一次，不根据判分重试。"""
        failures = []
        for _ in range(2):
            try:
                return judge(worker, row, list(row["scores"])), failures
            except (ValueError, KeyError, RuntimeError, TypeError, IndexError) as exc:
                if "预算" in str(exc):
                    raise
                failures.append(type(exc).__name__)
        return None, failures

    with ThreadPoolExecutor(max_workers=4) as pool:
        for start in range(0, len(rows), 4):
            batch = rows[start:start+4]
            tasks = [pool.submit(score,w,r) for w,r in zip(workers,batch)]
            for pos, task in enumerate(tasks,start):
                updated, errors = task.result()
                if errors:
                    report["errors"].append(dict(position=pos, errors=errors))
                if updated:
                    report["rows"].append(updated)
            meter.calls[:] = [c for w in workers for c in w.calls]
            done = report["rows"]
            report["summary"] = summarize([r for r in done if r.get("split")!="new_holdout"])
            report["splits"] = {k:summarize([r for r in done if r.get("split")==k])
                                for k in old.get("splits",{})}
            report["yuan"] = sum(c["yuan"] for c in meter.calls)
            path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
            print(len(done), round(report["yuan"],6), flush=True)
    if len(report["rows"]) != len(rows):
        raise RuntimeError("存在未完成的重评项，详见报告 errors")


BANK_HASH = "2c9a8eae5630e56e7c29e608f8d39e69b57be6883427cc48fd7eea693e05711f"


def suite():
    """校验冻结的百题基准，分组与题号固定。"""
    from hashlib import sha256
    raw = (ROOT / "scripts/rag100.json").read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != BANK_HASH:
        raise ValueError("题库已改变，请另建评测版本")
    return json.loads(raw)


EXTRA_HASH = "0f346f35aae6b8e5ce35634a400ee1a4fec90493c057629aeacd23b45777ef0b"


def extra_suite():
    """新增留出题不计入原百题的分母。"""
    from hashlib import sha256
    raw = (ROOT / "scripts/rag20_holdout.json").read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != EXTRA_HASH:
        raise ValueError("独立评测版本不一致")
    return json.loads(raw)


def run_suite(meter, model, resume=None, *, extended=False):
    """按开发集、留出集顺序执行，每题保存进度，断点恢复沿用累计费用。"""
    bank = suite()
    path = ROOT / "storage" / datetime.now().strftime("rag100-%Y%m%d-%H%M%S.json")
    report = dict(bank=BANK_HASH, model=model, judge="qwen-plus", calls=meter.calls,
                  prompt=FORMAT, class_rules=CLASS_RULES, rows=[])
    if resume:
        path = (ROOT / "storage" / resume).resolve()
        if path.parent != (ROOT/"storage").resolve() or not path.match("rag100-*.json"):
            raise ValueError("无效报告名")
        prior = json.loads(path.read_text(encoding="utf8"))
        if any(prior.get(k) != report[k] for k in ("bank","model","judge","prompt","class_rules")):
            raise ValueError("基准或评分配置已变")
        meter.calls.extend(prior["calls"])
        report["rows"].extend(prior["rows"])
    else:
        path.parent.mkdir(exist_ok=True)
        path.touch(exist_ok=False)
    print(path, flush=True)
    if resume:
        extended = prior.get("extra_bank") == EXTRA_HASH
    if extended:
        bank = bank + extra_suite()
        report["extra_bank"] = EXTRA_HASH
    done = {r["id"] for r in report["rows"]}
    with (closing(style_store.client()) as db, patch.object(user_profile, "current", return_value={}),
          patch.object(style_store, "dashscope", meter.call)):
        for item in sorted(bank, key=lambda x: x["split"]):
            if item["id"] in done:
                continue
            try:
                row = evaluate(db, meter, item["case"], model)
                report["rows"].append(dict(row, id=item["id"], split=item["split"]))
            finally:
                report["yuan"] = sum(c["yuan"] for c in meter.calls)
                report["summary"] = summarize([r for r in report["rows"] if r["split"] != "new_holdout"])
                report["splits"] = {k:summarize([r for r in report["rows"] if r["split"]==k])
                                    for k in dict.fromkeys(i["split"] for i in bank)}
                temp = path.with_suffix(".tmp")
                temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
                temp.replace(path)
                print(len(report["rows"]), round(report["yuan"],5), flush=True)


def main():
    """显式启动十题计费试跑，每题保存结果，失败保留已用额度记录。"""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--extended", action="store_true", help="百题复测并另跑二十道新留出题")
    mode.add_argument("--suite", action="store_true", help="正式百题双组评测")
    mode.add_argument("--resume", help="续跑指定百题报告，预算含已完成请求")
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--rescore", help="仅重评 storage 中指定的十题、百题或120题原始报告，需 --budget")
    parser.add_argument("--budget", type=float)
    parser.add_argument("--model", choices=["deepseek-flash"], default="deepseek-flash")
    args = parser.parse_args()
    if not any((args.run, args.rescore, args.suite, args.extended, args.resume)):
        for _, question, _, _ in CASES:
            print(question)
        return
    if not args.budget or not 0 < args.budget <= 5:
        parser.error("请显式指定 --budget，范围 (0, 5] 元")
    meter = Meter(args.budget)
    if args.suite or args.resume or args.extended:
        return run_suite(meter, args.model, args.resume, extended=args.extended)
    if args.rescore:
        source = (ROOT / "storage" / args.rescore).resolve()
        if source.parent != (ROOT / "storage").resolve() or not any(source.match(p) for p in ("rag-pilot-*.json","rag100-*.json")):
            parser.error("请指定 storage 中的 rag-pilot 或 rag100 报告")
        return replay(source, meter)
    report = dict(model=args.model, judge="qwen-plus", calls=meter.calls, rows=[])
    path = ROOT / "storage" / datetime.now().strftime("rag-pilot-%Y%m%d-%H%M%S.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=False)
    print(path, flush=True)
    with (closing(style_store.client()) as db, patch.object(user_profile, "current", return_value={}),
          patch.object(style_store, "dashscope", meter.call)):
        for i, case in enumerate(CASES, 1):
            try:
                row = evaluate(db, meter, case, args.model)
                report["rows"].append(row)
                print(i, {k:v["pass"] for k,v in row["scores"].items()},flush=True)
            finally:
                report["summary"] = summarize([r for r in report["rows"] if r["split"] != "new_holdout"])
                report["yuan"] = sum(x["yuan"] for x in meter.calls)
                path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
