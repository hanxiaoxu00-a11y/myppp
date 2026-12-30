"""命令行聊天入口。日常直接接话，每轮按阈值检索 Milvus，不相关自然不注入。

入口：python -B -m scripts.chat [--ask 消息...] [--no-rag]。
会话命令：/oc 列出七个角色，按名字或快捷命令切换，/pu 返回阿蒲，/morse 开关双语摩斯码，/refs 查看最近检索来源，
/rag 开关检索，/new 重置上下文，/quit 退出。
内部顺序：角色与命令解析（switch_request、morse、character_hits）
→ 检索（retrieve/selected）→ 组装提示词（build_prompt）→ 调用模型（reply）→ 清理思考标签（dialogue_only）。
依赖：prompts/ 下的人设、data/works/、Milvus 四个微博相关集合及五个资料集合、
config/models.yaml 指定的供应商密钥；完整对话默认仅在内存中，长期记忆单独保存在本机。
"""
import argparse
import sqlite3
from datetime import date
from functools import partial
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import morse
from backend.config import ROOT, HISTORY_TURNS
from backend.bootstrap import LazySearch
from backend.infrastructure.memory import Session
from backend.infrastructure.persona_feedback import mark_reply
from backend.infrastructure.long_term_memory import MemoryStore
from backend.application.long_term_memory import candidate, category, extract, recall
from backend.application.memory_worker import MemoryWorker
from backend.infrastructure.ai import complete, validate, request as dashscope
from backend.style_store import client, embed, TABLE, INTERACTIONS, KNOWLEDGE, MEMES
from backend.domain.catalog import OC, FICTION, VIDEO_LABEL
from backend.application.characters import (ALIASES, PROFILES, VOICES, OC_ROWS, BY_ALIAS, TATA,
                                            PU, OC_IDS, OC_FILTER, COMMANDS, switch_request,
                                            character_hits, oc_menu)
from backend.application.prompts import build_prompt
from backend.application import chat, retrieval
from backend.application.chat import EmptyReply, dialogue_only, turn
from backend.application.retrieval import selected


def retrieve(c, text, include_works=False):
    """兼容旧调用签名，将向量化服务注入检索用例。"""
    return retrieval.retrieve(c, text, include_works, embed=embed)


def reply(history, text, hits, role=PU, *, memories=()):
    """把角色对应的模型适配器注入回复用例。"""
    return chat.reply(history, text, hits, role, memories=memories, complete=lambda role, msgs: complete(role, msgs, dashscope))


def memory_command(store, role, text):
    """管理命令只在本地执行，不交给模型。"""
    command, *args = text.split()
    if command not in ("/memories", "/forget", "/source"):
        return False
    if store is None:
        print("长期记忆未开启，请使用 --memory 启动。")
    elif command == "/memories":
        rows = store.entries(role, include_pending=True)
        details = store.details(role)
        print(role, "的长期记忆" if rows else "暂无长期记忆")
        for number, topic, fact in rows:
            method, status, stamp = details.get(number, ("旧记录", "有效", "时间未知"))
            print(f"[{category(topic)} · {method} · {status} · {stamp}]")
            print(number, fact)
    elif len(args) == 1 and args[0].isdecimal() and len(args[0]) <= 18:
        number = int(args[0])
        if command == "/source":
            rows = store.sources(role, number)
            if rows is None:
                print("未找到该编号。")
            elif not rows:
                print("无原文来源（旧记忆或保存时未开启历史）。")
            else:
                for thread, message, stamp, content in rows:
                    print(f"会话 #{thread} 消息 #{message} · {stamp} UTC · 你 > {content}")
        else:
            print("已删除事实，历史原文仍保留。用 --history 启动后 /new 可切断旧上下文。"
                  if store.forget(role, number) else "未找到该编号。")
    else:
        print(f"用法 {command} 编号")
    return True


def main():
    """命令行聊天入口。日常直接接话，查资料时才检索 Milvus。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--ask", nargs="+", help="依次发送若干条消息后退出")
    parser.add_argument("--no-rag", action="store_true")
    # 兼容旧启动命令，来源改为仅手动查询。
    parser.add_argument("--refs", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--memory", action=argparse.BooleanOptionalAction,
                        help="本地长期记忆，交互默认开启，--ask 默认关闭")
    parser.add_argument("--history", action=argparse.BooleanOptionalAction,
                        help="保存聊天原文并自动续聊，交互默认开启，--ask 默认关闭，独立于长期事实记忆")
    parser.add_argument("--extract-memory", action=argparse.BooleanOptionalAction,
                        help="每满 5 条候选原话后台调用角色模型一次，可能收费，交互默认开启，需历史和事实记忆")
    args = parser.parse_args()
    interactive = args.ask is None
    enabled = interactive if args.memory is None else args.memory
    if args.history is None:
        args.history = interactive
    if args.extract_memory is None:
        args.extract_memory = interactive and enabled and args.history
    if args.extract_memory and not (enabled and args.history):
        parser.error("--extract-memory 需要 --history 和 --memory，交互聊天默认已启用 --memory")
    database = MemoryStore(ROOT / "storage" / "long_term.sqlite3")
    store = database if enabled else None
    archive = database if args.history else None
    if archive:
        try:
            archive.enable_history()
            if args.extract_memory:
                archive.enable_queue()
        except (sqlite3.Error, OSError):
            parser.error("无法初始化聊天历史，未开始聊天。请检查本地存储。")
        print("历史已开启，本地保存原文，最近对话将随请求发送给模型。/new 另开会话，旧记录保留。")
    if enabled:
        print("长期记忆已开启，相关资料会随对话发给模型。/memories 查看，/source 编号查原话，/forget 编号删除，--no-memory 禁用。")
    rag = not args.no_rag
    validate(ALIASES)
    memory, hits, search = Session(archive), [], LazySearch(client, retrieve)
    worker = None
    if args.extract_memory:
        print("批量记忆已开启，每个角色每满 5 条候选原话会发给该角色模型，可能产生额外费用。用 --no-extract-memory 关闭。")
        worker = MemoryWorker(database, complete)
        worker.start()
    role = PU
    bilingual = False
    flagged = None
    print("星际来信 · AI 角色    /oc 角色菜单   /pu 阿蒲   /morse 双语   /不像 标记阿蒲上一轮   /refs 来源   /rag 开关检索   /new 重置   /quit 退出")
    try:
        for s in (args.ask or iter(lambda: input("\n你 > "), "/quit")):
            s = s.strip()
            if not s:
                continue
            if s == "/不像":
                history = memory.history(role)
                if role != PU or not history:
                    print("请在阿蒲回复后标记。")
                elif history[-1] is flagged:
                    print("这轮已经标记。")
                else:
                    try:
                        number = mark_reply(ROOT, history)
                        flagged = history[-1]
                        print(f"已在本地标记 #{number}，含最近至多两轮。运行人格校准时可选择出题。")
                    except (OSError, sqlite3.Error):
                        print("标记保存失败，请重试。")
                continue
            if s == "/quit":
                break
            try:
                if memory_command(store, role, s):
                    continue
            except (sqlite3.Error, OSError):
                print("长期记忆操作失败。")
                continue
            if s == "/rag":
                rag = not rag
                print("检索已开启" if rag else "检索已关闭")
                continue
            if s == "/new":
                flagged = None
                try:
                    memory.clear()
                except (sqlite3.Error, OSError):
                    print("新会话创建失败，仍在原会话。")
                    continue
                role = PU
                hits = []
                bilingual = False
                continue
            if s != "/refs":
                target, s = switch_request(s, role)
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
                respond = reply
                changes = {}
                if store:
                    today = date.today()
                    changes = extract(s, today)
                    try:
                        facts = recall(store.entries(role), s, changes, today)
                        if facts:
                            respond = partial(reply, memories=[f"当前日期 {today}", *facts])
                    except (sqlite3.Error, OSError, ValueError):
                        print("长期记忆读取失败，本轮仅使用短期上下文。")
                try:
                    answer, hits = turn(memory, role, s, rag, search, respond)
                except EmptyReply:
                    print("本轮没有聊天正文，请重试。")
                    continue
                if store or archive:
                    try:
                        enqueue = worker is not None and not changes and candidate(s)
                        database.save(role, changes, dialogue=(s, answer) if archive else None,
                                      enqueue=enqueue)
                        if enqueue:
                            worker.wake.set()
                    except (sqlite3.Error, OSError):
                        print("本轮未存入本地数据库，重启后无法恢复本轮。")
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
                    kind = {TABLE:"风格", KNOWLEDGE:"背景", MEMES:"别名", FICTION:h.get("branch")}.get(h["collection"])
                    label = (f"互动 · {row['pattern']}" if h["collection"] == INTERACTIONS
                             else f"{kind} · {row['source']} {row['original_date']}")
                    if row.get("source") == "xhs_video":
                        label = f"{kind} · {VIDEO_LABEL} · {row.get('original_date') or '日期待核'}"
                    print(f"  {tag} {h['distance']:.3f} {label} {h['id']} {row['text']}")
    except (sqlite3.Error, OSError):
        raise SystemExit("聊天读写失败，已停止。请检查本地存储。")
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        if worker:
            worker.close()
        search.close()


if __name__ == "__main__":
    main()
