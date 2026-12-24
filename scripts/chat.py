"""命令行聊天入口。日常直接接话，查资料时才检索 Milvus。

入口：python -B -m scripts.chat [--ask 消息...] [--no-rag]。
会话命令：/oc 列出七个角色，按名字或快捷命令切换，/pu 返回阿蒲，/morse 开关双语摩斯码，/refs 查看最近检索来源，
/rag 开关检索，/new 重置上下文，/quit 退出。
内部顺序：角色与命令解析（switch_request、morse、greeting/local_reply/profile_matches/character_hits）
→ 检索（retrieve/selected）→ 组装提示词（build_prompt）→ 调用模型（reply）→ 清理旁白（dialogue_only）。
依赖：prompts/ 下的人设、data/works/、Milvus 四个微博相关集合及五个资料集合、
config/models.yaml 指定的供应商密钥；聊天记录只保存在内存，不落盘。
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import morse
from backend.config import ROOT, HISTORY_TURNS
from backend.bootstrap import LazySearch
from backend.infrastructure.memory import Session
from backend.infrastructure.ai import complete, validate, request as dashscope
from backend.style_store import client, embed, TABLE, INTERACTIONS, KNOWLEDGE, MEMES
from backend.domain.catalog import OC
from backend.application.characters import (ALIASES, PROFILES, VOICES, OC_ROWS, BY_ALIAS, TATA,
                                            PU, OC_IDS, OC_FILTER, COMMANDS, switch_request,
                                            character_hits, oc_menu)
from backend.application.intent import (local_reply, profile_matches, conversation_hint, greeting,
                                        lookup_query, mentions_shisi, SHISI, CARDS)
from backend.application.prompts import build_prompt
from backend.application import chat, retrieval
from backend.application.chat import EmptyReply, dialogue_only, turn
from backend.application.retrieval import selected


def retrieve(c, text, include_works=False, cards=()):
    """兼容旧调用签名，将向量化服务注入检索用例。"""
    return retrieval.retrieve(c, text, include_works, cards, embed=embed)


def reply(history, text, hits, role=PU):
    """把角色对应的模型适配器注入回复用例。"""
    return chat.reply(history, text, hits, role, complete=lambda role, msgs: complete(role, msgs, dashscope))


def main():
    """命令行聊天入口。日常直接接话，查资料时才检索 Milvus。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--ask", nargs="+", help="依次发送若干条消息后退出")
    parser.add_argument("--no-rag", action="store_true")
    # 兼容旧启动命令，来源改为仅手动查询。
    parser.add_argument("--refs", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    rag = not args.no_rag
    validate(ALIASES)
    memory, hits, search = Session(), [], LazySearch(client, retrieve)
    role = PU
    bilingual = False
    print("星际来信 · AI 角色    /oc 角色菜单   /pu 阿蒲   /morse 双语   /refs 来源   /rag 开关检索   /new 重置   /quit 退出")
    try:
        for s in (args.ask or iter(lambda: input("\n你 > "), "/quit")):
            s = s.strip()
            if not s:
                continue
            if s == "/quit":
                break
            if s == "/rag":
                rag = not rag
                print("检索已开启" if rag else "检索已关闭")
                continue
            if s == "/new":
                memory.clear()
                role = PU
                hits = []
                bilingual = False
                continue
            if s != "/refs":
                target, s = switch_request(s)
                if not target and (s == "/oc" or s.startswith("/oc ")):
                    print(oc_menu())
                    continue
                if target:
                    role, hits = target, []
                    if not s:
                        hello = VOICES[role]["hello"] if role != PU else "嗯，我在。"
                        print(role, ">", morse.render(hello) if bilingual and role == PU else hello)
                        continue
                if role == PU:
                    mode = morse.mode_request(s)
                    if mode:
                        bilingual = not bilingual if mode == "toggle" else mode == "on"
                        hits = []
                        print("中文和摩斯码双语已开启" if bilingual else "摩斯码双语已关闭")
                        continue
                    phrase = morse.translation_request(s)
                    if phrase is not None:
                        hits = []
                        print(role, ">", morse.render(phrase))
                        continue
                try:
                    answer, hits = turn(memory, role, s, rag, search, reply)
                except EmptyReply:
                    print("本轮没有聊天正文，请重试。")
                    continue
                print(role, ">", morse.render(answer) if bilingual and role == PU else answer)
            if s == "/refs":
                if not hits:
                    print("  本轮没有引用资料。")
                for h in hits:
                    row = h["entity"]
                    if "rank" in h:
                        tag = "已送入提示词" if selected(h) else "候选未采用"
                        print(f"  {tag} · {h['reason']} · 相似度 {h['distance']:.3f} · {h['collection']} · {h['id']} · {row['title']} · {row['kind']}")
                        print(f"    data/works/{row['source']}")
                        if selected(h):
                            print("   ", row["text"])
                        continue
                    if h["collection"] == OC:
                        print(f"  已参考 虚构角色 · {row['name']} {row['source']['date']} {row['source']['id']} {row['text']}")
                        continue
                    tag = "已参考" if selected(h) else "未采用"
                    kind = {TABLE:"风格", KNOWLEDGE:"背景", MEMES:"别名"}.get(h["collection"])
                    label = (f"互动 · {row['pattern']}" if h["collection"] == INTERACTIONS
                             else f"{kind} · {row['source']} {row['original_date']}")
                    print(f"  {tag} {h['distance']:.3f} {label} {h['id']} {row['text']}")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        search.close()


if __name__ == "__main__":
    main()
