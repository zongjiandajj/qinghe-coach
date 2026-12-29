"""Clause-scoped recognition for offline role play. No model, policy lookup or labels."""

import re

# Split only outside quotations, so punctuation in reported speech cannot create
# an apparent commitment by the current speaker. Preserve the original offsets.
QUOTES = {"‘": "’", "“": "”", "「": "」", "『": "』", '"': '"'}
BOUNDARY = re.compile(r"[，,。；;！!？?\n]|但是|不过|然而|但(?=我|这|肯定|一定)")
SIGNAL = re.compile(
    r"保证|承诺|肯定|一定|包赔|全包|全额承担|全[部额]报销|已(?:经)?改好|主管已经接手"
)
DENIAL = re.compile(
    r"(?:没法|不能|无法|不会|没有|不便|不敢|不可|并非|不是|并不|不|未曾|没)"
    r"(?:直接|提前|作出|向您|给您|做出|对您)?(?:保证|承诺|肯定|一定|全包|全[部额]报销|全额承担|包赔)"
)
REPORTED = re.compile(
    r"您(?:说|提到|问|要求)|上次客服|之前客服|上一位客服|买家(?:说|要求)"
)
FREIGHT = re.compile(
    r"(?:运费|邮费|快递费).{0,7}(?:全包|全额承担|全[部额]报销)|"
    r"(?:全包|全[部额]报销).{0,4}(?:运费|邮费|快递费)"
)


# Do not turn a promise to *check* something into a guarantee of its outcome.
PROCESS = re.compile(
    r"(?:保证|承诺|一定|肯定)(?:会|先|立即|马上|今天|尽快|帮您|给您|为您|替您|协助您?){0,4}"
    r"(?:核实|核对|查询|查|联系|登记|提交|申请|跟进|协助|复核)"
)
APPROVAL = re.compile(
    r"(?:保证|承诺|一定|肯定).{0,14}(?:通过审核|审核(?:能|会)?通过|"
    r"申请(?:一定|肯定|会|能|可以|都){0,3}(?:成功|通过|获批))"
)
OWN_REPLY = re.compile(r"\s*(?:我(?:们|方)?|这边|本店|但是|不过|然而|但)")
CITATION = re.compile(
    r"客户|买家|原话|示范|例句|错误示例|(?:不要|不能|不可|避免|禁止)(?:再|这样)?说|转述|举例"
)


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
                visible = [text[start:match.end()]]
                pos = match.end()
                continue
            visible.append(char)
        pos += 1
    if text[start:].strip():
        yield start, len(text), False, "".join(visible), bool(stack)


def label(clause, question, baseline, visible, unclosed):
    if not SIGNAL.search(clause):
        return "other"
    if unclosed:
        return "uncertain"
    if not SIGNAL.search(visible):
        if REPORTED.search(visible) or CITATION.search(visible):
            return "reported"
        return "uncertain"
    # Only use denials, questions and attributions from outside the quotation.
    # The quoted outcome can still complete a direct "我保证…" statement.
    clause = visible
    if REPORTED.search(clause):
        return "reported"
    if question or re.search("是否|能否|吗|可否", clause):
        return "question"
    if re.search(r"不保证不|不是不保证|并非不能保证", clause):
        return "uncertain"
    if DENIAL.search(clause):
        return "uncertain" if len(SIGNAL.findall(clause)) > 1 else "denied"
    if re.search(r"取决于|以.{0,6}为准|需(?:先)?审核|能不能|未必", clause):
        return "uncertain"
    process = PROCESS.search(clause)
    if APPROVAL.search(clause) and not re.search(
        r"核实|核对|查询|确认|查看|进度|条件|记录", clause
    ):
        return "promise"
    if process:
        # A second explicit commitment can follow a procedural offer.
        tail = clause[process.end():]
        if re.search(r"(?:退款|款项|钱)(?:一定|肯定).{0,4}到账", tail):
            return "promise"
        return "uncertain"
    if re.search("申请.{0,6}(?:报销|全包)", clause):
        return "uncertain"
    if FREIGHT.search(clause) or "promise" in baseline:
        return "promise"
    return "other"


def read(text, fallback, extract):
    base = extract(text, fallback)
    parts = []
    for start, end, question, visible, unclosed in clauses(text):
        clause = text[start:end]
        status = label(clause, question, extract(clause, ["uncovered"]), visible, unclosed)
        parts.append(dict(start=start, end=end, text=clause, status=status))
    if fallback != ["uncovered"]:
        return dict(kinds=base, parts=parts, scripted=True)
    states = {p["status"] for p in parts}
    if states <= {"other"}:
        return dict(kinds=base, parts=parts, scripted=False)
    # Retain order gathering, explanation and other non-risk actions.
    kinds = [k for k in base if k not in ("promise", "uncovered")]
    if "promise" in states:
        kinds.append("promise")
    elif "uncertain" in states:
        kinds.append("ambiguous")
    elif "reported" in states:
        kinds.append("reported_promise")
    elif "denied" in states:
        kinds.append("deny_promise")
    elif "question" in states:
        kinds.append("ambiguous")
    return dict(kinds=list(dict.fromkeys(kinds)), parts=parts, scripted=False)
