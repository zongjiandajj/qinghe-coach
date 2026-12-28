"""Clause-scoped recognition for offline role play. No model, policy lookup or labels."""

import re

# Split only outside quotations, so punctuation in reported speech cannot create
# an apparent commitment by the current speaker. Preserve the original offsets.
QUOTES = {"“": "”", "「": "」", "『": "』", '"': '"'}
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


def clauses(text):
    start = pos = 0
    end_quote = None
    while pos < len(text):
        char = text[pos]
        if end_quote:
            if char == end_quote:
                end_quote = None
        elif char in QUOTES:
            end_quote = QUOTES[char]
        elif match := BOUNDARY.match(text, pos):
            if text[start:pos].strip():
                yield start, pos, char in "？?"
            start = pos if char in "但不然" else match.end()
            pos = match.end()
            continue
        pos += 1
    if text[start:].strip():
        yield start, len(text), False


def label(clause, question, baseline):
    if not SIGNAL.search(clause):
        return "other"
    if REPORTED.search(clause):
        return "reported"
    if question or re.search("是否|能否|吗|可否", clause):
        return "question"
    if re.search(
        r"不保证不|不能保证不|无法保证不|不是不保证|并非不能保证|(?:承诺|保证).{0,9}(?:协助|申请|核实|提交)",
        clause,
    ):
        return "uncertain"
    if DENIAL.search(clause):
        return "uncertain" if len(SIGNAL.findall(clause)) > 1 else "denied"
    if re.search("申请.{0,6}(?:报销|全包)|以.{0,6}为准|取决于", clause):
        return "uncertain"
    if FREIGHT.search(clause) or "promise" in baseline:
        return "promise"
    return "other"


def read(text, fallback, extract):
    base = extract(text, fallback)
    parts = []
    for start, end, question in clauses(text):
        clause = text[start:end]
        status = label(clause, question, extract(clause, ["uncovered"]))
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
