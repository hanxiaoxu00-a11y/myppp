"""与外部服务无关的对话规则：清理思考标签并管理完整问答的滑动窗口。"""
import re


class EmptyReply(RuntimeError):
    """标记模型未返回可显示正文的情况。"""
    pass


def dialogue_only(raw):
    """清理思考标签，保留句中括号和围栏代码。"""
    text = re.sub(r"<(think|thinking|analysis)>.*?(?:</\1>|\Z)", "", raw, flags=re.I | re.S)
    parts = text.split("```")
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(r"(?m)^[ \t]*\r?\n", "", parts[i])
    return "```".join(parts).strip()


def remember(history, user, answer, turns):
    """仅在正文有效时提交一整轮，失败重试不会丢失最早一轮。"""
    if not answer:
        raise EmptyReply("模型返回空内容")
    history.extend([user, {"role":"assistant", "content":answer}])
    del history[:-2*turns]
    return answer
