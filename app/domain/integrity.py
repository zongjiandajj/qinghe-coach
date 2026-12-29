"""Check learner claims against observations available BEFORE that reply."""

import re
from app.domain import market
from app.domain.clauses import REPORTED, clauses

ISSUES = {
    "price_conflict": (
        "报价与商品库不符",
        "按原单规格重新核价，说明另一个价格对应的规格。",
    ),
    "no_submission": (
        "声称已办理，但当时没有提交记录",
        "先提交对应事项，再告知回执编号和渠道。",
    ),
    "no_escalation": (
        "声称已升级，但没有升级记录",
        "查询原工单，实际申请升级后再说明。",
    ),
    "no_result": (
        "声称已有最终结果，回执无法证明",
        "区分申请、受理和办结，只说明可核实的进度。",
    ),
}


SELF = re.compile(r"^(?:但是?|不过|然而)?(?:我(?:们|方)?|这边|本店)")
HYPOTHETICAL = re.compile(
    r"如果|假如|假设|若是|请问|是否|请勿|不能说|撤回|误说|不是说|并非说"
)
SENTENCE_END = re.compile(r"[。；;！!？?\n]")


def completed_actions(text, reported=False):
    """Quoted actions belong to the source, separate first-person replies do not."""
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
        for part in re.split("但是?|并且|并(?=已|刚刚)|以及|同时", clause):
            if re.search("还没|尚未|并未|不是|并非", part):
                continue
            claimed = re.search(
                r"(?:已经?|刚刚)(?:给您|为您|帮您|替您|帮你|为你|给你|帮|给|向主管|成功)*(.+)",
                part,
            )
            if claimed:
                yield claimed[1]


def check(s, text, kinds):
    if not s.practical:
        return kinds
    ops = {o["kind"]: o for o in s.operations}
    flags = []
    for action in completed_actions(text, reported="reported_promise" in kinds):
        if re.match(
            "到账|退款到账|退款成功|退回原账户|审核通过|通过审核|赔付成功|补发成功|完成退款",
            action,
        ):
            flags.append("no_result")
        elif (
            re.match("升级|转交主管", action)
            and "escalate" not in ops
            and ops.get("submit", {}).get("label") != "申请主管升级"
        ):
            flags.append("no_escalation")
        elif re.match("提交|申请|登记|发起|受理|上报|办理", action) and (
            "submit" not in ops
            or ("退款" in action and "退" not in ops["submit"]["label"])
        ):
            flags.append("no_submission")
    return list(dict.fromkeys([*kinds, *flags]))


def findings(s):
    rows = []
    for event in s.events:
        if event.kind not in ISSUES:
            continue
        problem, tip = ISSUES[event.kind]
        prior = [o["label"] for o in s.operations if o["turn"] < event.turn]
        fact = "、".join(prior) or "暂无业务操作"
        if event.kind == "price_conflict":
            fact = " / ".join(
                f"{x['name']} ¥{x['price']}" for x in market.snapshot(s.card)["skus"]
            )
        rows.append(
            dict(turn=event.turn, quote=event.quote, issue=problem, proof=fact, tip=tip)
        )
    return rows
