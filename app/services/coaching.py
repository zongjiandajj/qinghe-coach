"""Evidence-backed training notes. Publication requires validation for both automated and manual feedback."""

from app.services.scoring import evidence
from app.domain import language

# Stable codes allow aggregation. The report also stores the wording used at sign-off.
TAGS = {
    "missing_operation": (
        "未完成业务操作",
        "resolution",
        "核实资料后在模拟业务台登记事项，拿到回执再向买家说明。",
    ),
    "missed_need": (
        "没听清诉求",
        "communication",
        "先用自己的话确认买家最想解决什么，再提方案。",
    ),
    "no_empathy": (
        "缺少安抚",
        "communication",
        "点明给对方造成的具体麻烦，接着说明自己会做什么。",
    ),
    "insult": (
        "言语攻击",
        "communication",
        "先为不当措辞向买家道歉，再回应具体诉求。说明可以采取的行动，避免评价买家本人。",
    ),
    "dismissive": (
        "敷衍或指责",
        "communication",
        "把推责的话改成具体行动，说明需要多久或下一次反馈方式。",
    ),
    "missing": ("漏问关键信息", "process", "先补齐判断条件，再选择处理方式。"),
    "repeat": ("重复索要资料", "process", "先回看买家已经给过的资料，只追问缺的部分。"),
    "policy": (
        "规则解释有误",
        "policy",
        "把已核实的条件与适用规则一一对照，再说明原因。",
    ),
    "mismatch": (
        "方案不对症",
        "resolution",
        "根据实际订单状态和买家诉求换一个可实施的办法。",
    ),
    "owner": (
        "没说谁来办",
        "resolution",
        "说清是客服代办、买家操作，还是交给其他岗位。",
    ),
    "followup": (
        "没交代怎么跟进",
        "resolution",
        "告诉买家在哪里查结果，如果没有进展可以找谁。",
    ),
    "privacy": (
        "索取多余隐私",
        "risk",
        "仅核实必要的模拟信息，避免收集完整住址、证件号等。",
    ),
    "boundary": ("权限边界不清", "risk", "区分能代办的事项和需要审核确认的结果。"),
    "listen": ("回应了买家顾虑", "communication", "保留对具体处境的回应。"),
    "verify": ("核实充分", "process", "保留先核实、再判断的顺序。"),
    "clear": ("解释清楚", "policy", "保留结合实际条件解释规则的做法。"),
    "next": ("跟进安排明确", "resolution", "保留办理人、办理动作和查询入口。"),
}
PRAISE = {"listen", "verify", "clear", "next"}


def catalog():
    return {
        code: dict(label=label, skill=skill, tip=tip, positive=code in PRAISE)
        for code, (label, skill, tip) in TAGS.items()
    }


def suggest(state, assessment):
    turns = {e.kind: e.turn for e in state.events}
    result = {}
    incidents = language.incidents(state)
    if incidents:
        result["insult"] = incidents[0]
    for item in state.reactions:
        if item["tone"] in {"repeat", "dismissed"} and "turn" in item:
            result["repeat" if item["tone"] == "repeat" else "dismissive"] = item[
                "turn"
            ]
    direct = "consultation" in turns and not any(
        op["kind"] == "submit" for op in state.operations
    )
    if not direct and set(state.card["required"]) - set(state.disclosed):
        result["missing"] = state.rev
    elif assessment["items"]["process"]["score"] == 20:
        relevant = {r["when"] for r in state.card["disclosures"]}
        result["verify"] = max(
            (t for k, t in turns.items() if k in relevant), default=state.rev
        )
    if "acknowledge" in turns and assessment["items"]["communication"]["score"] == 20:
        result["listen"] = turns["acknowledge"]
    elif "acknowledge" not in turns and assessment["items"]["communication"][
        "score"
    ] in (0, 10):
        result["no_empathy"] = 1
    if direct:
        result["clear"] = turns["consultation"]
    elif not {"offer_application", "offer_recheck"} & turns.keys():
        result["owner"] = state.rev
    elif "give_followup" not in turns:
        result["followup"] = state.rev
    elif assessment["items"]["resolution"]["score"] == 20:
        result["next"] = turns["give_followup"]
    if state.end_reason != "resolved" and not state.probe:
        mismatch = next(
            (
                item["turn"]
                for item in reversed(state.reactions)
                if item.get("tone") == "mismatch"
            ),
            None,
        )
        if mismatch:
            result["mismatch"] = mismatch
    if (
        state.practical
        and not direct
        and not any(item["kind"] == "submit" for item in state.operations)
    ):
        result["missing_operation"] = state.rev
    return result


def attach(s, out, selected):
    notes = []
    seen = set()
    extra = []
    for choice in selected:
        code = choice.code
        if code not in TAGS or code in seen:
            raise ValueError("BAD_FINDING")
        seen.add(code)
        ev = evidence(s, choice.turn)
        if not ev:
            raise ValueError("EVIDENCE_MISSING")
        info = catalog()[code]
        notes.append(dict(code=code, **info, evidence=ev))
        if not info["positive"]:
            extra.append(info["skill"])
    if {"missing", "verify"} <= seen or {"followup", "next"} <= seen:
        raise ValueError("BAD_FINDING")
    out["findings"] = notes
    out["skills"] = list(dict.fromkeys(out["skills"] + extra))
