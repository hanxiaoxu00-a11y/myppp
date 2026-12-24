"""只判断资料检索范围和人物指代，不生成回复或逐句指定接话方式。"""
import json
import re
from backend.config import ROOT
from backend import works
from backend.application.characters import PU, BY_ALIAS, name_pattern, character_hits

SHISI = json.loads((ROOT / "prompts/relationships.json").read_text(encoding="utf8"))["shisi"]
CARDS = json.loads((ROOT / "data/works/profile/cards.json").read_text(encoding="utf8"))


def profile_matches(text):
    """按最长关键词排序；角色问题、私人关系不混入个人档案。"""
    key = re.sub(r"\s+", "", text).casefold()
    if mentions_shisi(text) or character_hits(text) or re.search(
            r"(?:我|朋友|同学|妈妈|爸爸)(?:的)?(?:生日|家乡|老家|高中|初中|本科|硕士|社团|学历|留学)|生日快乐|我想学|祝你|我喜欢|我爱", key):
        return []
    if any(alias in key for alias, role in BY_ALIAS.items() if role != PU and alias != "谶") or key.startswith("谶"):
        return []
    if "生日" in key and not re.search(r"你|蒲熠星|阿蒲|蒲蒲|eazin|^生日[？?]?$", key):
        return []
    if key.startswith(("我", "刚", "今天", "昨天", "明天")) and not re.search(r"你|蒲熠星|阿蒲|蒲蒲", key):
        return []
    matches = []
    for card in CARDS:
        size = max((len(word) for word in card["keys"] if word.casefold() in key), default=0)
        if size:
            matches.append((size, card))
    return [card for _, card in sorted(matches, key=lambda item: -item[0])[:3]]


SHORT_NAME = name_pattern(SHISI["short_names"])


def mentions_shisi(text):
    """判断是否明确提到关系配置中的人物，排除数字等歧义。"""
    if any(alias in text for alias in SHISI["aliases"]):
        return True
    return bool(re.search(
        rf"(?:^|你[跟和与]|你女朋友|你对象|说起|关于|认识|问问){SHORT_NAME}"
        r"(?=$|[，。？！?!、]|跟你|和你|她|是谁|是你|最近|近况|怎么样|还|现在|的微博|的近况|感情|关系|呢|分手|结婚|在一起|过得|咋样|如何)",
        re.sub(r"\s+", "", text)))


def lookup_query(text, history):
    """闲聊默认不查。追问作品时只补上作品名，不把上一轮私聊发去向量化。"""
    if mentions_shisi(text):
        return ""
    # 用户身份来自本机会话资料，不向作品库查询。
    if re.search(r"我(?:是谁|叫(?:什么|啥)|的(?:名字|昵称|称呼))", text) and not character_hits(text):
        return ""
    if re.search(r"不要查|不用查|不想听介绍|只是想|陪我聊|记不记得我|记得我|我刚才|我之前说|我说过|猜猜我", text):
        return ""
    if re.search(r"(?:哪首歌|哪本书).*(?:好听|好看|适合我|推荐)|推荐.*(?:歌|书)", text):
        return ""
    # 感叹或评价也可能在聊角色，先匹配本地身份，避免因为不是问句就丢掉设定。
    if character_hits(text):
        return text
    detail = re.search(
        r"作词|作曲|编曲|谁写|谁唱|哪首|哪本|词眼|创作背景|创作灵感|发行|出版|"
        r"翻唱|出自|出处|共同母题|谁设计|设计了什么|封面|原型|哪年|哪一期|首专|"
        r"什么时候(?:写|唱|发|出|上|参加)|(?:哪个|哪位)角色|角色是谁", text)
    if detail:
        if not works.titles(text) and re.search(r"它|这首|那首|这本|那本|这部|那个|^那|^谁|^词眼|^作[词曲]", text):
            for msg in reversed(history[-8:]):
                if msg["role"] != "user":
                    continue
                names = works.titles(msg["content"])
                if names:
                    if len(names)==1:
                        return f"《{next(iter(names))}》{text}"
                    break
        return text
    if re.search(r"读者怎么看|哪个角色|星际猎手.{0,6}角色|为什么.{0,8}(?:名字|外号)|你当年辞职|"
                 r"制作名单|(?:讲讲|聊聊|介绍).{0,10}背景|为什么叫|你.{0,8}参加过|"
                 r"写过哪些|英文名|你.{0,4}养了|(?:三个瓜|三只瓜|瓜瓜家族)", text):
        return text
    if re.search(r"几只猫|养了几只|说说.{0,8}来历|的由来|"
                 r"你.{0,8}(?:以前|小时候|毕业|读的|学的|老家|家乡|生日|专业|讨厌自己的名字)|"
                 r"微博.{0,8}(?:说|写|发)|读者怎么看|你说过|你写过|哪些作品|哪所大学|哪个学校",text):
        return text
    if re.search(r"是谁|叫什么|介绍一下|讲讲|查一下|帮我查|为什么|什么含义|什么意思|有什么|怎么理解|讲的什么|关于什么|怎么来的|怎么看待|聊聊",text):
        if works.titles(text) or profile_matches(text) or re.search("小说(?!家)|这首歌|那首歌|专辑|作品|哲学|微博",text):
            return text
    return ""
