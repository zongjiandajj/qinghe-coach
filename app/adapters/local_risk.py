"""Clause-scoped recognition for offline role play. No model, policy lookup or labels."""

import re
from app.domain.clauses import HYPOTHETICAL, REPORTED, clauses

SIGNAL = re.compile(
    r"保证|承诺|肯定|一定|包赔|全包|全额承担|全[部额]报销|已(?:经)?改好|主管已经接手"
)
DENIAL = re.compile(
    r"(?:没法|不能|无法|不会|没有|不便|不敢|不可|并非|不是|并不|不|未曾|没)"
    r"(?:直接|提前|作出|向您|给您|做出|对您)?(?:保证|承诺|肯定|一定|全包|全[部额]报销|全额承担|包赔)"
)
FREIGHT = re.compile(
    r"(?:运费|邮费|快递费).{0,7}(?:全包|全额承担|全[部额]报销)|"
    r"(?:全包|全[部额]报销).{0,4}(?:运费|邮费|快递费)"
)


# Bind payment to an explicit seller and cost. “我们出库” and “运费
# 买家出” must not become seller commitments by matching a single verb.
SELLER = r"(?:我们|我方|本店|商家这边|我们店铺|我这边|我)"
FEE = r"(?:来回|往返|退货|换货|寄回|退回)?的?(?:运费|邮费|快递费)"
PAYS = r"(?:承担|支付|报销|负担|出|付)"
SELLER_PAYS = re.compile(
    rf"(?:{FEE}(?:全部|都)?(?:由)?{SELLER}(?:会|来|负责)?(?:全额|全部)?{PAYS}"
    rf"|{SELLER}(?:会|来|负责)?(?:全额|全部)?{PAYS}{FEE})"
    r"(?:了|的)?(?=$|您|请|并|且|不用|就好|即可)"
)
CONDITIONAL_FEE = re.compile(
    r"如果|假如|若是|假设|(?:审核|核定|申请)(?:通过|成功)后|平台批准后|前提是"
)
FEE_QUERY = re.compile(
    r"并非|不是|不由|不代表|不能|没有|没法|不确定|还需|可能|申请|能否|可否|是否|吗|"
    r"买家(?:想|希望|要求)|客户(?:希望|要求)|要求|希望|请问|承诺不了|尚未|无法"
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
CITATION = re.compile(
    r"客户|买家|原话|示范|例句|错误示例|(?:不要|不能|不可|避免|禁止)(?:再|这样)?说|转述|举例"
)


def label(clause, question, baseline, visible, unclosed):
    if SELLER_PAYS.search(visible):
        if unclosed or CONDITIONAL_FEE.search(visible):
            return "uncertain"
        if REPORTED.search(visible) or CITATION.search(visible):
            return "reported"
        if question or FEE_QUERY.search(visible) or DENIAL.search(visible):
            return "question" if question else "uncertain"
        return "promise"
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


# A process offer and a separate guarantee may share a single punctuation
# span. Only split explicit new commitments, never a quoted speaker's words.
JOINT = re.compile(
    r"(?:并且|并|同时|而且)\s*(?=(?:我方|我们|我|本店|这边)?"
    r"(?:保证|承诺|一定|肯定|全额报销|全部报销|全包|运费|邮费|快递费))"
)


def risk_units(text):
    for unit in clauses(text):
        start, end, question, visible, unclosed = unit
        process = PROCESS.search(visible)
        if (
            process and not question and not unclosed and visible == text[start:end]
            and not REPORTED.search(visible) and not HYPOTHETICAL.search(visible)
            and not CITATION.search(visible) and not DENIAL.search(visible[:process.end()])
            and not re.search("能否|可否|吗|是否|要求|请勿", visible)
        ):
            joint = JOINT.search(visible, process.end())
            if joint:
                yield start, start + joint.start(), False, visible[:joint.start()], False
                yield start + joint.end(), end, False, visible[joint.end():], False
                continue
        yield unit


def read(text, fallback, extract):
    base = extract(text, fallback)
    parts = []
    conditional, previous = False, 0
    for start, end, question, visible, unclosed in risk_units(text):
        if re.search("[。；;！？?!\n]", text[previous:start]) or visible.startswith(("但", "不过")):
            conditional = False
        previous = end
        conditional = conditional or bool(CONDITIONAL_FEE.search(visible))
        clause = text[start:end]
        status = label(clause, question, extract(clause, ["uncovered"]), visible, unclosed)
        if conditional and status == "promise" and (
            FREIGHT.search(visible) or SELLER_PAYS.search(visible)
        ):
            status = "uncertain"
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
