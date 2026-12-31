"""Shared clause boundaries and speaker cues for offline checks."""

import re

# Split only outside quotations, so punctuation in reported speech cannot create
# an apparent commitment by the current speaker. Preserve the original offsets.
QUOTES = {"‘": "’", "“": "”", "「": "」", "『": "』", '"': '"'}
BOUNDARY = re.compile(r"[，,。；;！!？?\n]|但是|不过|然而|但(?=我|这|肯定|一定)")
REPORTED = re.compile(
    r"您(?:说|提到|问|要求)|上次客服|之前客服|上一位客服|买家(?:说|要求)"
)
OWN_REPLY = re.compile(r"\s*(?:我(?:们|方)?|这边|本店|但是|不过|然而|但)")


def clauses(text):
    start = pos = 0
    stack = []
    visible = []
    while pos < len(text):
        char = text[pos]
        if stack and char == stack[-1]:
            stack.pop()
            if not stack and OWN_REPLY.match(text, pos + 1):
                # The speaker can change after a quote even without punctuation.
                yield start, pos + 1, False, "".join(visible), False
                start, visible = pos + 1, []
        elif char in QUOTES:
            if not stack:
                visible.append(" ")
            stack.append(QUOTES[char])
        elif not stack:
            if match := BOUNDARY.match(text, pos):
                if text[start:pos].strip():
                    yield start, pos, char in "？?", "".join(visible), False
                start = pos if len(match[0]) > 1 or char == "但" else match.end()
                visible = [text[start : match.end()]]
                pos = match.end()
                continue
            visible.append(char)
        pos += 1
    if text[start:].strip():
        yield start, len(text), False, "".join(visible), bool(stack)


SELF = re.compile(r"^(?:但是?|不过|然而)?(?:我(?:们|方)?|这边|本店)")
HYPOTHETICAL = re.compile(
    r"如果|假如|假设|若是|请问|是否|请勿|不能说|撤回|误说|不是说|并非说"
)
SENTENCE_END = re.compile(r"[。；;！!？?\n]")


def statement_spans(text, reported=False):
    """Yield only the visible parts the learner is stating as facts."""
    indirect, conditional = reported, False
    previous = 0
    for start, end, question, visible, _ in clauses(text):
        if SENTENCE_END.search(text[previous:start]):
            indirect, conditional = reported, False
        previous = end
        clause = re.sub(r"\s+", "", visible)
        if SELF.match(clause) and not re.search(
            "我(?:们)?(?:的)?(?:上次|之前|上一位)?客服(?:说|提到|保证)", clause
        ):
            indirect = False
        if REPORTED.search(clause) or re.search("顾客说|客户说|你说|您表示", clause):
            indirect = True
        if HYPOTHETICAL.search(clause):
            conditional = True
        if indirect or conditional or question or "吗" in clause:
            continue
        yield start, end, clause


def statements(text, reported=False):
    for _, _, clause in statement_spans(text, reported):
        yield clause
