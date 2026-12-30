"""运行 python -m scripts.persona_quiz；--history 查记录，--retry 题号原题重测。"""
import argparse
import json
import random
import sqlite3
from backend.application.persona_quiz import REASONS, TOPICS, draft, parse_choice, parse_reasons
from backend.config import ROOT
from backend.infrastructure import ai
from backend.infrastructure.persona_feedback import feedback_db, record, save_question


def quiz_request(endpoint, **params):
    """只给出题请求扩大输出空间，日常聊天仍使用原配置。"""
    limit = "max_completion_tokens" if "max_completion_tokens" in params else "max_tokens"
    params[limit] = max(params.get(limit) or 0, 4096)
    response = ai.request(endpoint, **params)
    if isinstance(response, dict) and response.get("choices"):
        choice = response["choices"][0]
        if choice.get("finish_reason") == "length":
            print("模型输出达到长度上限，将尝试保留已完成的题目。")
    return response


def complete(role, messages):
    return ai.complete(role, messages, transport=quiz_request)


def show(db, q):
    """按固定编号展示历次判断，标明当时未明确否定的选项。"""
    print(f"\n题 #{q['id']}  {q['scene']}")
    options = json.loads(q["options"])
    trail = [[] for _ in options]
    if q["mark_id"]:
        created = db.execute("SELECT datetime(created,'localtime') FROM marks WHERE id=?",
                             (q["mark_id"],)).fetchone()[0]
        print(created, "聊天时标记不像：1")
        trail[0].append("聊天时排除")
    for row in db.execute("SELECT *, datetime(created,'localtime') AS stamp FROM attempts "
                          "WHERE question_id=? ORDER BY id", (q["id"],)):
        ids = [str(i+1) for i in json.loads(row["rejected"])]
        label = {"skip": "跳过", "none": "全部可接受", "reject": "排除 " + "、".join(ids)}
        print(row["stamp"], label[row["status"]], row["note"])
        for i, reasons, rewrite in db.execute(
                "SELECT option_index,reasons,rewrite FROM attempt_annotations "
                "WHERE attempt_id=? ORDER BY option_index", (row["id"],)):
            labels = "、".join(REASONS.get(code, code) for code in json.loads(reasons))
            print(f"  {i+1}. {options[i]}")
            if labels:
                print("     原因：", labels)
            if rewrite:
                print("     改写：", rewrite)
        for i, states in enumerate(trail, 1):
            if row["status"] == "reject":
                states.append("排除" if str(i) in ids else "未排除")
            else:
                states.append("跳过" if row["status"] == "skip" else "可接受")
    for i, (text, states) in enumerate(zip(options, trail), 1):
        print(f"  {i}. {text}  [{' → '.join(states) or '未作答'}]")


def annotate(order, rejected, options):
    targets = {letter: i for letter, i in zip("ABCDE", order) if i in rejected}
    print("  ".join(f"{code} {label}" for code, label in REASONS.items()))
    while True:
        try:
            raw = input("排除原因（统一填 2 或 23，分别填如 A2 C13，回车跳过）> ")
            reasons = parse_reasons(raw, targets)
            break
        except ValueError as exc:
            print(exc)
    rewrites = {}
    while True:
        letters = input(f"想改写哪条？可多选 {''.join(targets)}，回车跳过 > ").strip().upper()
        if all(letter in targets for letter in letters):
            break
        print("请只输入已排除的字母。")
    for letter in dict.fromkeys(letters):
        i = targets[letter]
        print(letter, options[i])
        text = input("你的改写（回车略过）> ").strip()
        if text:
            rewrites[i] = text
    return reasons, rewrites


def ask(db, q):
    """盲测时隐藏旧记录，作答后可通过历史命令对照。"""
    options = json.loads(q["options"])
    order = list(range(5))
    random.shuffle(order)
    print(q["scene"])
    for letter, i in zip("ABCDE", order):
        print(letter, options[i])
    while True:
        raw = input("排除哪些？如 B 或 BD，ALL 全排，NONE 都可接受，SKIP 跳过，Q 退出 > ").strip()
        if raw.upper() == "Q":
            return False
        try:
            status, rejected = parse_choice(raw, order)
            break
        except ValueError as exc:
            print(exc)
    reasons, rewrites = annotate(order, rejected, options) if rejected else ({}, {})
    note = "" if status == "skip" else input("备注或当下心情（回车略过）> ").strip()
    record(db, q["id"], order, rejected, status, note, reasons=reasons, rewrites=rewrites)
    return True


def generate(db, count):
    """每组最多带一道标记题，用户同意后才将该段原文交给模型。"""
    ids = []
    mark = db.execute("SELECT * FROM marks WHERE NOT EXISTS "
                      "(SELECT 1 FROM questions WHERE mark_id=marks.id) ORDER BY id LIMIT 1").fetchone()
    if mark:
        messages = json.loads(mark["context"])
        scene = "\n".join(("你：" if item["role"] == "user" else "阿蒲：") + item["content"]
                          for item in messages[:-1])
        original = messages[-1]["content"]
        print(f"待复盘 #{mark['id']}\n{scene}\n原答：{original}")
        if input("允许把以上内容发给配置的模型生成候选回复？[y/N] ").strip().lower() == "y":
            try:
                for text, options in draft(complete, [], scene, original):
                    ids.append(save_question(db, text, options, mark["id"]))
            except (ValueError, RuntimeError, OSError) as exc:
                print("复盘题请求或解析失败：", exc)
            if not ids:
                print("复盘题生成失败，原标记保留。")
    seen = {row[0] for row in db.execute("SELECT scene FROM questions")}
    for attempt in range(2):
        remaining = count - len(ids)
        if not remaining:
            break
        topics = random.sample(TOPICS, remaining)
        try:
            for scene, options in draft(complete, topics):
                if scene not in seen:
                    seen.add(scene)
                    ids.append(save_question(db, scene, options))
        except ValueError as exc:
            print("出题格式异常：", exc)
        except (RuntimeError, OSError) as exc:
            print("出题请求失败：", exc)
            break
        if len(ids) < count:
            print(f"还缺 {count - len(ids)} 题，可能有缺项、重复或缺少具体发言。"
                  + ("将补出一次。" if attempt == 0 else ""))
    return ids


def retry_id(db, number, *, manual=False):
    """全排后同场景另存新版，普通复测继续沿用原选项。"""
    versions = db.execute("""
        SELECT id, scene, options, mark_id FROM questions
        WHERE scene=(SELECT scene FROM questions WHERE id=?) ORDER BY id
    """, (number,)).fetchall()
    if not versions:
        return number
    latest = versions[-1]
    last = db.execute("SELECT rejected FROM attempts WHERE question_id=? AND status!='skip' "
                      "ORDER BY id DESC LIMIT 1", (latest["id"],)).fetchone()
    if not last or len(json.loads(last[0])) != len(json.loads(latest["options"])):
        return latest["id"]
    private = any(row["mark_id"] is not None for row in versions)
    if private or manual:
        if private:
            print("该场景含聊天标记，换新会发送原场景和历版回复。")
        if input("允许调用模型生成新选项（可能收费）？[y/N] ").strip().lower() != "y":
            return None
    avoid = [text for row in versions for text in json.loads(row["options"])]
    for _ in range(2):
        try:
            for scene, options in draft(complete, [], scene=latest["scene"], avoid=avoid):
                return save_question(db, scene, options)
        except ValueError as exc:
            print("换题格式异常：", exc)
        except (RuntimeError, OSError) as exc:
            print("换题请求失败：", exc)
            break
    print("未生成合格的新选项，保留历史，跳过本题。")
    return None


def mixed_round(db, count):
    """满 30 天的已答题随机抽一至两道，跳过不算判断，题量保持不变。"""
    # rejected 保存排序后的原始选项下标，展示字母变化不会造成误判。
    # 旧版只有主题名的题保留历史和手动复测，不编造原题语境。
    placeholders = ",".join("?" for _ in TOPICS)
    due = db.execute(f"""
        SELECT question_id, julianday('now') - julianday(MAX(created)) AS days,
               COUNT(DISTINCT rejected) > 1 AS changed
        FROM attempts
        WHERE question_id IN (
            SELECT MAX(q.id) FROM questions q
            JOIN attempts a ON a.question_id=q.id
            WHERE a.status IN ('reject', 'none') AND q.scene NOT IN ({placeholders})
            GROUP BY q.scene
        ) AND status IN ('reject', 'none')
        GROUP BY question_id
        HAVING MAX(created) <= datetime('now', '-30 days')
        ORDER BY question_id
    """, TOPICS).fetchall()
    # 时间权重取平方根，避免很久以前的题过度占优；排除集合变过则翻倍。
    weights = [(days / 30) ** 0.5 * (2 if changed else 1) for _, days, changed in due]
    old = []
    if due:
        for _ in range(min(len(due), random.randint(1, 2))):
            index = random.choices(range(len(due)), weights=weights, k=1)[0]
            number = retry_id(db, due.pop(index)[0])
            if number is not None:
                old.append(number)
            weights.pop(index)
    fresh = generate(db, count - len(old))
    if not fresh:
        return []
    ids = fresh + old
    random.shuffle(ids)
    return ids


def main():
    """随机出题，离线查看记录或按题号重测。"""
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--history", nargs="?", type=int, const=0, help="查看全部或指定题号的记录")
    modes.add_argument("--retry", type=int, help="指定题号复测，全排后需调用模型换新")
    modes.add_argument("--count", type=int, choices=range(5, 11), help="指定随机题数量")
    args = parser.parse_args()
    with feedback_db(ROOT) as db:
        if args.history is not None:
            print("按固定编号回看，未排除不等于认可。")
            for q in db.execute("SELECT * FROM questions WHERE ?=0 OR scene="
                                "(SELECT scene FROM questions WHERE id=?) ORDER BY id",
                                (args.history, args.history)):
                show(db, q)
            return
        if args.retry is not None:
            number = retry_id(db, args.retry, manual=True)
            if number is None:
                return
            ids = [number]
        else:
            count = args.count or random.randint(5, 10)
            print(f"准备 {count} 题，使用当前阿蒲模型，可能产生 API 费用。")
            ids = mixed_round(db, count)
            if len(ids) < count:
                print(f"仅生成 {len(ids)} 道合格题。")
        for i, number in enumerate(ids, 1):
            q = db.execute("SELECT * FROM questions WHERE id=?", (number,)).fetchone()
            if not q:
                print("题号不存在。")
                return
            print(f"\n[{i}/{len(ids)}]", end=" ")
            if not ask(db, q):
                break
            print("已保存。")
        print("查看记录：python -m scripts.persona_quiz --history")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n已退出，已提交的答案保留。")
    except (OSError, sqlite3.Error) as exc:
        raise SystemExit("无法读写人格校准库，请检查存储目录。") from exc
