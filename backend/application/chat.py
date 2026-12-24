"""聊天用例。按需取证、组装消息，只有取得有效正文后才提交历史。"""
from backend.domain.conversation import EmptyReply, dialogue_only, remember
from backend.config import HISTORY_TURNS
from backend.ports import Complete, Memory
from backend.application.characters import PU, character_hits
from backend.application.intent import lookup_query, profile_matches, conversation_hint, greeting, local_reply
from backend.application.prompts import build_prompt

def reply(history, text, hits, role=PU, *, complete: Complete):
    """组合提示词与最近的对话，回复有效时才追加并截断历史。"""
    user = {"role":"user", "content":text}
    answer = local_reply(text, role)
    if role == PU and history and greeting(text):
        answer = None
    if not answer:
        hint = conversation_hint(text) if role == PU else ""
        prompt = build_prompt([] if hint else hits, role)
        if hint:
            prompt += "\n" + hint
        messages = [{"role":"system", "content":prompt}, *history[-2*HISTORY_TURNS:], user]
        answer = dialogue_only(complete(role, messages))
    return remember(history, user, answer, HISTORY_TURNS)


def turn(memory: Memory, role, text, rag, search, respond):
    """处理单轮对话。角色资料可以本地命中，只有需要外部检索时才打开连接。"""
    history = memory.history(role)
    hits = []
    if rag and role != PU:
        hits = character_hits(text, role)
    elif rag and (query := lookup_query(text, history)):
        hits = character_hits(query) or search(query, include_works=True, cards=profile_matches(query))
    return respond(history, text, hits, role), hits
