"""与外部服务无关的对话规则：清理旁白并管理完整问答的滑动窗口。"""
import re

class EmptyReply(RuntimeError):
    """标记模型未返回可显示正文的情况。"""
    pass


def dialogue_only(raw):
    """清理模型夹在消息里的旁白，保留正常括号和代码。"""
    text = re.sub(r"<(think|thinking|analysis)>.*?(?:</\1>|\Z)", "", raw, flags=re.I | re.S)
    action = re.compile(r"停顿|眨眼|眨眨|笑了|轻笑|微笑|笑出|捂嘴|歪头|推了推|挑眉|叹气|沉默|手机屏幕|对话框|内心|心想|思考|旁白|动作|心理活动|^笑$|^刚把.*(?:拿下|放下|端起|放回)")
    parts = text.split("```")
    for i in range(0, len(parts), 2):
        clean = re.sub(r"[（(]([^()（）\n]*)[）)]",
                       lambda m: "" if action.search(m[1].strip()) else m[0], parts[i])
        parts[i] = re.sub(r"(?m)^[ \t]*\r?\n", "", clean)
    return "```".join(parts).strip()



def remember(history, user, answer, turns):
    """仅在正文有效时提交一整轮，失败重试不会丢失最早一轮。"""
    if not answer:
        raise EmptyReply("模型返回空内容")
    history.extend([user, {"role":"assistant", "content":answer}])
    del history[:-2*turns]
    return answer
