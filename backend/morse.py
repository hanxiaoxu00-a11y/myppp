"""本地摩斯码转换：把文字转成点划，供试聊里的“摩斯密码”玩法使用。

用途：
- mode_request / translation_request：识别“开启双语”“用摩斯码怎么说”等请求；
- encode：按“字母间空格、词间斜线”编码；romanize：汉字转拼音（优先 pypinyin，Windows 下回退系统 ICU）；
- render：输出“原文 + 点划”，点划只用于显示，不会写进后续聊天上下文。

边界：纯本地规则和转换，不联网、不调用大模型；被 scripts/chat.py 引用。
"""
import re
import unicodedata

CODES = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", (
    ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- "
    ".--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. "
    "----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----."
).split()))
CODES.update({".": ".-.-.-", ",": "--..--", "?": "..--..", "!": "-.-.--",
              "'": ".----.", "-": "-....-", "/": "-..-.", ":": "---...",
              "@": ".--.-.", "(": "-.--.", ")": "-.--.-", "=": "-...-",
              "+": ".-.-.", '"': ".-..-."})
KEY = r"(?:(?:摩斯|[摩莫]尔斯)(?:密码|电码|码)?|morse(?:\s+code)?)"
REQUESTS = [
    rf"(?:请)?用中文(?:和|与|加|\+){KEY}(?:双语)?(?:回复|回答|说)\s*[：:]?\s*(.+)",
    rf"(?:请问|帮我把|把|请把)?(.+?)\s*(?:用|的|转成|换成|翻译成|转为|写成|变成){KEY}(?:怎么(?:说|写|打|敲|表示)|是(?:什么|啥)|是什么样的)?",
    rf"(?:请|帮我)?用?{KEY}\s*(?:怎么(?:说|写|表示)|说|写|表示|翻译|发送|发给我|回复)\s*[：:]?\s*(.+)",
    rf"{KEY}\s*[：:]\s*(.+)",
]


def mode_request(text):
    """判断是否切换摩斯码双语模式。"""
    key = re.sub(r"[\s，。！？,!?]", "", text).lower()
    if key in ("/morseon", "/morseoff", "/morse"):
        return key[6:] or "toggle"
    if re.fullmatch(rf"(?:关闭|退出|取消|停止|不要再用)(?:中文(?:和|加|与|\+))?(?:{KEY})?(?:双语模式|双语回复|双语|模式|回复)|关闭{KEY}", key):
        return "off"
    if re.fullmatch(rf"(?:以后|接下来|从现在开始)?(?:请|都)?(?:开启|打开|切换到|用)?(?:中文(?:和|加|与|\+)){KEY}(?:双语)?(?:模式|回复|回答|聊天|回我|回复我)?(?:吧|好吗)?", key):
        return "on"
    if re.fullmatch(rf"(?:开启|打开)(?:{KEY}(?:双语)?模式|双语模式)", key):
        return "on"
    return None


def translation_request(text):
    """提取单次转码请求中的原文。"""
    if text.lower().startswith("/morse "):
        return text[7:].strip()
    query = re.sub(r"^(?:阿蒲|蒲蒲)[，, ]*", "", text).strip()
    if re.search(KEY + r"(?:怎么(?:说|写|打|敲|表示)|是(?:什么|啥))?[？?。呢呀啊]*$", query, re.I):
        query = query.rstrip("？?。呢呀啊")
    for pattern in REQUESTS:
        m = re.fullmatch(pattern, query, re.I)
        if m:
            return m[1].strip().strip("“”‘’「」\"")
    return None


def encode(text):
    """逐字转换摩斯码，未知字符报错。"""
    words = text.upper().split()
    if not words or any(c not in CODES for word in words for c in word):
        raise ValueError("请输入可转码的文字、数字或常用标点。")
    return " / ".join(" ".join(CODES[c] for c in word) for word in words)


def _windows_pinyin(text):
    """Windows 内置 ICU。只处理汉字段，长度按 UTF-16 码元计算。"""
    import ctypes as c
    icu = c.CDLL("icu.dll")
    ptr, num = c.c_void_p, c.c_int32
    op = icu.utrans_openU
    op.argtypes = [c.c_wchar_p, num, num, ptr, num, ptr, c.POINTER(num)]
    op.restype = ptr
    convert = icu.utrans_transUChars
    convert.argtypes = [ptr, ptr, c.POINTER(num), num, num, c.POINTER(num), c.POINTER(num)]
    convert.restype = None
    close = icu.utrans_close
    close.argtypes = [ptr]
    close.restype = None
    status = num()
    handle = op("Han-Latin", -1, 0, None, 0, None, c.byref(status))
    if not handle:
        raise ValueError("本机不支持汉字转拼音，请直接输入拼音。")
    try:
        length = num(len(text.encode("utf-16-le")) // 2)
        limit = num(length.value)
        buf = c.create_unicode_buffer(text, length.value * 16 + 32)
        convert(handle, buf, c.byref(length), len(buf), 0, c.byref(limit), c.byref(status))
        if status.value > 0:
            raise ValueError("拼音转写失败，请直接输入拼音。")
        return buf.value
    finally:
        close(handle)


def romanize(text):
    """规范化文字并将汉字转为拼音。"""
    import sys
    try:
        from pypinyin import lazy_pinyin, Style
    except ImportError:
        if sys.platform != "win32":
            raise ValueError("当前环境缺少拼音支持，请直接输入拼音。")
        result = _windows_pinyin(text)
    else:
        result = " ".join(lazy_pinyin(text, style=Style.NORMAL))
    result = re.sub("[üǖǘǚǜ]", "v", result.lower())
    return " " + "".join(c for c in unicodedata.normalize("NFD", result)
                         if not unicodedata.combining(c)) + " "


def render(text):
    """点划只用于显示，不把它们塞进后续聊天上下文。"""
    normalized = unicodedata.normalize("NFKC", text).translate(str.maketrans(
        {"。": ".", "、": ",", "’": "'", "“": '"', "”": '"', "—": "-", "~": " "}))
    try:
        roman = re.sub(r"[\u3400-\u9fff]+", lambda m: romanize(m[0]), normalized)
        words = " ".join(roman.upper().split())
        extra = sorted({c for c in words if c not in CODES and c != " "})
        if extra:
            words = " ".join("".join(c if c in CODES else " " for c in words).split())
        line = encode(words)
    except (ValueError, OSError, AttributeError) as exc:
        return f"{text}\n（无法转码，{exc}）"
    note = "（略过不支持的符号 " + "".join(extra) + "）" if extra else ""
    return f"{text}\n{line}{note}"
