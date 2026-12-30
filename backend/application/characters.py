"""加载角色注册表、构造别名索引，识别切换意图和本地设定命中。"""
import json
import re
from backend.config import ROOT, load
from backend.domain.catalog import OC

TATA = "塔塔"
PU = "阿蒲"
OC_DIR = ROOT / "data/works/oc"
OC_IDS = frozenset(json.loads((OC_DIR / "excluded_ids.json").read_text(encoding="utf8")))
OC_FILTER = "weibo_id not in " + json.dumps(sorted(OC_IDS))
OC_ROWS = [json.loads(line) for line in
           (OC_DIR / "characters.jsonl").read_text(encoding="utf8").splitlines() if line.strip()]
ROSTER = load("characters.yaml")
DISPLAY = {v["name"]: v["label"] for v in ROSTER.values()}
PROFILES = {DISPLAY[r["name"]]: r for r in OC_ROWS if r["kind"] == "身份"}
COMMANDS = {k: v["label"] for k, v in ROSTER.items()} | {"/pu": PU}
EXTRA_NAMES = {v["label"]: v["aliases"] for v in ROSTER.values()}
GENDERS = "；".join("、".join(v["name"] for v in ROSTER.values() if v["gender"] == gender)
                   + "均为" + gender for gender in dict.fromkeys(v["gender"] for v in ROSTER.values()))
ALIASES = {role: tuple(dict.fromkeys([role, r["name"], r["role"], *r["aliases"],
                                      *EXTRA_NAMES.get(role, [])])) for role, r in PROFILES.items()}
ALIASES[PU] = {PU, "蒲蒲", "噗噗", "蒲熠星", "蒲熠", "蒲星", "小说家", "星星","狐狸精","蒲鱼","蒲罗旺斯", "猫神大人"}
BY_ALIAS = {alias.lower(): role for role, names in ALIASES.items() for alias in names}


def oc_menu():
    """从角色注册表生成命令与别名菜单。"""
    lines = ["星际猎手 · 输入快捷命令或直接叫名字"]
    for command, role in COMMANDS.items():
        if role == PU:
            continue
        profile = PROFILES[role]
        name, title = profile["name"], profile["role"]
        others = "、".join(a for a in ALIASES[role] if a not in (name, title))
        lines.append(f"  {command:<10} {name} · {title}" + (f"（{others}）" if others else ""))
    return "\n".join(lines + ["  /pu        返回阿蒲"])


def name_pattern(names):
    """转义别名并按长度降序生成正则表达式。"""
    return "(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + ")"


ROLE_PATTERNS = {role: name_pattern(names) for role, names in ALIASES.items()}
ALL_NAMES = name_pattern(BY_ALIAS)
VOICES = json.loads((ROOT / "prompts/oc_voices.json").read_text(encoding="utf8"))


if len(DISPLAY) != len(ROSTER) or set(PROFILES) != set(VOICES) or set(PROFILES) != set(EXTRA_NAMES):
    raise ValueError("角色注册表、身份资料与问候配置不一致")


def switch_request(text, active=None):
    """识别显式切换和跨角色点名，叫当前角色时保留完整原话。"""
    command = re.fullmatch(r"(/[a-z]+)(?:[\s，,：:]+(.*))?", text, re.I | re.S)
    if command and command[1].lower() in COMMANDS:
        return COMMANDS[command[1].lower()], (command[2] or "").strip()
    called = BY_ALIAS.get(text.rstrip("~～！!？?。").lower())
    if called in PROFILES and called != active:
        return called, ""
    if not re.search(ALL_NAMES, text, re.I):
        return None, text
    prefix = rf"^(?:{ALL_NAMES}[，, ]+)?(?:请|麻烦)?(?:现在|今天)?"
    for role, name in ROLE_PATTERNS.items():
        talk = r"(?:聊聊天|聊天|聊聊|聊一?会儿?天?|说说?话|对话)"
        action = (rf"(?:(?:我)?(?:想要|想|要|可以|能不能|能)?(?:让我)?(?:和|跟|找){name}{talk}"
                  rf"|我(?:想|要)问(?:问|一下)?{name}|/oc\s+{name}"
                  rf"|(?:让|叫|换){name}(?:(?:出来|来)?(?:陪我|跟我|和我)?{talk}|出来|来)"
                  rf"|换{name}"
                  rf"|(?:切换到|切换成|切换|切回|换回|换成|换到){name}(?:人格|模式)?)")
        match = re.fullmatch(prefix + action + r"(?:一下)?(?:[，, ]?可以吗)?[吧呀啊嘛吗呢啦~～]*[？?！!。]*(?:[，,。！!？?：:\s]+(.*))?", text, re.S | re.I)
        if match:
            return role, (match[1] or "").strip()
        topic = re.fullmatch(prefix + rf"我(?:想要|想|要)(?:和|跟|找){name}聊聊(.+)", text, re.S | re.I)
        if topic and not topic[1].startswith(("的", "时", "会", "天吗")):
            return role, "聊聊" + topic[1]
    # 直接点名提问与第三人称询问分开，例如“谶，你是谁”和“谶是谁”。
    address = re.fullmatch(rf"({ALL_NAMES})[，,：: ]*\s*((?:你|早安|晚安|在吗|早上好).*)", text, re.I | re.S)
    if address and (target := BY_ALIAS[address[1].lower()]) != active:
        return target, address[2]
    return None, text


def production_question(text):
    """识别现实创作、巡演制作，角色关系与虚构剧情仍走角色分支。"""
    query = re.sub(r"\s+", "", text).lower()
    return bool(re.search(r"(?<![a-z])oc(?![a-z])|星际猎手", query)
                and re.search("巡演|演唱会|舞台设计|幕后|制作过程|创作初衷|创作灵感|编排|制作团队", query)
                and not re.search("谁是|是什么角色|什么关系|故事里|剧情里|身份|队长是谁|有哪些角色", query))


def contextual_alias(query, alias, name):
    """歧义称呼还需命中同一角色档案中的连续三个字，排除常见非人名语境。"""
    if not re.search(r"(?:^|[，。！？、]|说说|关于|那个)" + re.escape(alias), query):
        return False
    if alias == "谶" and re.search("谶语|谶言|谶纬|谶书|谶诗|成谶", query):
        return False
    context = query.replace(alias, " ")
    pieces = re.findall(r"(?=([\u4e00-\u9fff]{3}))", context)
    return any(piece in row["text"] for row in OC_ROWS if row["name"] == name
               for piece in pieces)


def character_hits(text, role=PU):
    """只返回本地虚构角色摘要，普通词不单独触发。"""
    query = re.sub(r"\s+", "", text).lower()
    if role == PU and production_question(query):
        return []
    universe = re.search(r"星际猎手|银河系旅行攻略.*(?:角色|成员|人设)|(?<![a-z])oc(?![a-z])", query)
    names = {PROFILES[role]["name"]} if role != PU else set()
    for label, r in PROFILES.items():
        for alias in ALIASES[label]:
            if alias.lower() not in query:
                continue
            if alias in {"猫猫", "队长", "酒吧老板", "半兽人"} and not universe:
                if not re.fullmatch(r"(?:介绍一下|说说|介绍|聊聊|你笔下的)?" + alias +
                                    r"(?:是谁|叫什么|的名字|的故事|是什么角色|呢)?[？?！!。]*", query):
                    continue
            if alias in {"铃兰", "谶", "阿毛", "剑灵", "义体人", "鱼大王"} and not universe:
                if not re.search(r"(?:^|介绍一下|聊聊|说说|介绍|、|和|与|跟|你写的|你笔下的|那个|喜欢)" + alias +
                                 r"(?:$|[？?！!，、]|是谁|叫什么|全名|本名|原名|是个|的|这个角色|和|跟|与|呢|为什么|有什么|是剑灵|是什么角色)", query):
                    if not contextual_alias(query, alias, r["name"]):
                        continue
                if alias == "铃兰" and re.search("花|养|种植|浇水|毒|植物|芳香", query):
                    continue
            names.add(r["name"])
            break
    if not names and not universe:
        return []
    result = {}
    for r in OC_ROWS:
        if r["kind"] != "身份" and r["name"] not in names:
            continue
        result.setdefault(r["text"], dict(id=r["id"], collection=OC, entity=r))
    return list(result.values())
