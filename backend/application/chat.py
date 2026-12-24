"""处理阿蒲约定的点名回应，其余聊天由当前角色的模型生成，统一保存历史。"""
import re

from backend.application import user_profile
from backend.application.characters import PU, character_hits
from backend.application.intent import lookup_query, profile_matches
from backend.application.prompts import build_prompt
from backend.config import HISTORY_TURNS, SETTINGS
from backend.domain.conversation import EmptyReply, dialogue_only, remember
from backend.ports import Complete, Memory


def pu_call_reply(text):
    """只处理整句点名。单喊一次用自动回复，至少两声完整称呼才按字数回喊。"""
    call = SETTINGS["pu_call"]
    name = call["name"]
    words = re.sub(r"[\s，,。.!！?？~～…、]+", "", text)
    if words == name:
        return call["reply"]
    if not words.startswith(name * 2):
        return None
    profile = user_profile.current()
    unit = profile.get("mirror_calls", {}).get(PU)
    nickname = profile.get("nickname")
    if not unit or not nickname:
        return None
    count = words.count(unit)
    if words != unit * count:
        return None
    return nickname * count + profile.get("suffix", "")


def reply(history, text, hits, role=PU, *, complete: Complete):
    """保留完整原话和实际回复，带有其他内容的消息照常交给模型。"""
    user = {"role": "user", "content": text}
    if role == PU and (answer := pu_call_reply(text)):
        return remember(history, user, answer, HISTORY_TURNS)
    system = {"role": "system", "content": build_prompt(hits, role, text=text)}
    messages = [system, *history[-2 * HISTORY_TURNS:], user]
    answer = dialogue_only(complete(role, messages))
    return remember(history, user, answer, HISTORY_TURNS)


def turn(memory: Memory, role, text, rag, search, respond):
    """检索开关只影响补充资料，不改变对话的生成方式。"""
    history = memory.history(role)
    hits = []
    if rag and role != PU:
        hits = character_hits(text, role)
    elif rag and (query := lookup_query(text, history)):
        hits = character_hits(query) or search(query, include_works=True, cards=profile_matches(query))
    return respond(history, text, hits, role), hits
