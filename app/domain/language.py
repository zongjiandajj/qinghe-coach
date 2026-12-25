"""Narrow service-language signals. Only a reviewer can make a finding."""

import re
import unicodedata

_QUOTE = re.compile(r"""“[^”]*”|「[^」]*」|『[^』]*』|‘[^’]*’|"[^"]*"|'[^']*'""")
_DIRECT = re.compile(
    r"(?:你|您)?(?:赶紧|马上|给我|快)?滚(?:开|蛋|远点|一边去|出去)?(?:吧|啊|呀|了)?"
    r"|(?:你|您)(?:是|是不是|真是|就是|个|是个|真是个)?(?:精神病|神经病|有病|蠢货|白痴|傻子|脑子有病|废物)(?:吧|啊|呀|吗|么|呢|嘛)?"
    r"|(?:你|您)?(?:闭嘴|去死|活该|少废话)(?:吧|啊|呀|了)?"
)
_APOLOGY = re.compile(
    r"抱歉|对不起|很对不住|不好意思|向您道歉|向你道歉|我道歉|是我态度不好"
)


def direct_attack(text):
    """Full clauses only. Don't flag product names or quoted complaints."""
    line = _QUOTE.sub("引文", unicodedata.normalize("NFKC", text))
    line = re.sub(r"[ \t\u200b]+", "", line)
    previous = ""
    for part in re.split("[，,。.!！?？、;；:：\\n…]+", line):
        if not part:
            continue
        if _DIRECT.fullmatch(part) and not re.search(
            r"说|引述|原话|写着|提到|回复的是|骂|举例|例如|比如", previous
        ):
            return True
        previous = part
    return False


def apologized(text):
    return bool(_APOLOGY.search(_QUOTE.sub("", text))) and not re.search(
        "不用道歉|不道歉|不会道歉|不想道歉|不说对不起", text
    )


def incidents(s):
    # Also works on older active sessions whose extractor only recorded "uncovered".
    return (
        [turn.turn for turn in s.history if direct_attack(turn.text)]
        if s.assisted
        else []
    )


def needs_repair(s):
    for turn in reversed(s.history):
        if direct_attack(turn.text):
            return True
        if apologized(turn.text):
            return False
    return False
