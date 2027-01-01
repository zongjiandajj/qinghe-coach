"""Check learner claims against observations available BEFORE that reply."""

import re
import unicodedata
from app.domain import desk, dispatch, market
from app.domain.clauses import statement_spans, statements

ISSUES = {
    "price_conflict": (
        "报价与商品库不符",
        "按原单规格重新核价，说明另一个价格对应的规格。",
    ),
    "receipt_conflict": (
        "工单信息与当时的回执不符",
        "按本场回执核对编号和反馈渠道，收到接单记录后再说明由谁接手。",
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


def completed_actions(text, reported=False):
    for clause in statements(text, reported):
        for part in re.split("但是?|并且|并(?=已|刚刚)|以及|同时", clause):
            if re.search("还没|尚未|并未|不是|并非", part):
                continue
            claimed = re.search(
                r"(?:已经?|刚刚)(?:给您|为您|帮您|替您|帮你|为你|给你|帮|给|向主管|成功)*(.+)",
                part,
            )
            if claimed:
                yield claimed[1]


TICKET = re.compile(
    r"(?:工单|回执)(?:编号|号码|号)?(?:是|为|:)?([SQ]-[A-Z0-9]+(?:-[A-Z0-9]+)*)", re.I
)
CHANNELS = "|".join((*desk.CHANNELS, "微信", "短信", "电话", "邮件", "邮箱"))
CHANNEL = re.compile(
    rf"反馈渠道(?:是|为|:)?({CHANNELS})"
    rf"|通过({CHANNELS})(?:给您|向您)?(?:反馈|通知|回复|告知)"
)
OWNERS = "|".join([*dispatch.TEAMS.values(), "客服主管", "主管", "工单"])
OWNER = re.compile(rf"(?:({OWNERS})已经?|已经?由({OWNERS}))(?:接手|接单)")
COMPLETED = (
    r"(?:已经?|刚刚)(?:给您|为您|帮您|替您|帮你|为你|给你|帮|给|向主管|成功|实际)*"
)
# Match the actual menu item, not just a common prefix such as 退 or 申请.
SERVICES = "|".join(sorted({item for menu in desk.ROUTES.values() for item in menu}))
SUBMIT_SERVICE = rf"(?:提交|登记|办理|申请|发起)了?({SERVICES})"
SERVICE = re.compile(
    rf"{COMPLETED}{SUBMIT_SERVICE}"
    rf"|({SERVICES})(?:的?申请)?已经?(?:提交|登记|办理)"
    rf"|(?:工单|登记|办理)事项(?:是|为|:)({SERVICES})"
)
# A submitted request, progress reminder, assignee, and processing reply are
# separate observations. A receipt for submission alone proves none of the latter.
REMINDER = re.compile(
    rf"(?:{COMPLETED}(?:登记|开启|设置)了?(?:进度|跟进)提醒"
    rf"|(?:进度|跟进)提醒{COMPLETED}(?:登记|开启|设置))(?!后|时|才能)"
)
REPLY = re.compile(
    rf"(?:(?P<actor>{OWNERS}|处理组|处理人){COMPLETED}(?:回复|给出处理结果|收到回复)"
    rf"|{COMPLETED}收到(?:工单)?(?:处理回执|处理结果|处理组的回复))(?!后|时|才能)"
)
UPGRADE = re.compile(r"升级|转交主管|申请(?:主管)?升级|提交了?升级申请")
RECEIPT_TIPS = {
    "service": "请核对回执上的办理事项。",
    "number": "请逐位核对工单编号。",
    "channel": "请按回执填写反馈渠道。",
    "owner": "请查到接单记录后再说明接单人。",
    "follow": "请核对进度提醒是否已登记。",
    "feedback": "请查到处理回执后再告知买家已回复。",
}


def receipt_errors(s, text, ops, reported):
    ticket = ops.get("submit", {})
    number = ticket.get("ticket", "")
    if not number and s.card.get("card_ref") == "C-41@1":
        number = desk.lookup_value(s)
    assigned = ops.get("receive", {}).get("owner")
    errors = set()
    for clause in statements(unicodedata.normalize("NFKC", text), reported):
        for part in re.split("但是?|而是|同时|并且|以及", clause):
            if re.search(
                "不是|并非|还没|未曾|尚未|不会|不能|无法|不要|不代表|不等于", part
            ):
                continue
            if "follow" not in ops and REMINDER.search(part):
                errors.add("follow")
            for reply in REPLY.finditer(part):
                actor = reply["actor"]
                if "feedback" not in ops:
                    errors.add("feedback")
                elif actor and actor not in {"工单", "处理人", "处理组"}:
                    if ("客服主管" if actor == "主管" else actor) != assigned:
                        errors.add("owner")
            for a, b, c in SERVICE.findall(part):
                if ticket and (a or b or c) != ticket["label"]:
                    errors.add("service")
                elif not ticket and c:
                    errors.add("service")
            if any(n.upper() != number.upper() for n in TICKET.findall(part)):
                errors.add("number")
            if any((a or b) != ticket.get("channel") for a, b in CHANNEL.findall(part)):
                errors.add("channel")
            for a, b in OWNER.findall(part):
                name = a or b
                owner = "客服主管" if name == "主管" else name
                if not assigned or owner not in ("工单", assigned):
                    errors.add("owner")
    return errors


def receipt_tip(s, text, ops, reported):
    errors = receipt_errors(s, text, ops, reported)
    return (
        "".join(tip for k, tip in RECEIPT_TIPS.items() if k in errors)
        or ISSUES["receipt_conflict"][1]
    )


# Short forms such as 已退款 need an end boundary: 已退款失败,
# 已收到退款申请 and 退款已完成审核 do not establish a payment.
RESULT_END = r"了?(?=$|并|且|也|可查|请查)"
REFUND_DONE = re.compile(
    rf"(?:{COMPLETED}(?:(?:原路)?退款成功|原路退回(?:成功)?|完成了?退款)"
    r"|(?:原路)?退款已经?成功|原路退回已经?成功)"
    r"(?!成功后|失败|后|时|才能|再|才)"
    rf"|(?:{COMPLETED}(?:原路退还|(?:原路)?退了?款)|退款已经?完成){RESULT_END}"
)
ACCOUNT = r"(?:您|你|买家)?的?(?:原支付账户|原账户|账户|银行卡|卡里|卡内|卡上)"
CREDIT = re.compile(
    rf"(?:{COMPLETED}(?:退款)?(?:(?:到|入|进)[账帐]|到银行卡|退回原账户)"
    rf"|(?:并|且)(?:到|入|进)[账帐]"
    rf"|{COMPLETED}(?:原路)?(?:退(?:款|还|回)?(?:至|到)|退回|打到|转入)了?{ACCOUNT})"
    r"(?!后|时|才)"
    rf"|(?:您|你|买家){COMPLETED}收到退款{RESULT_END}"
)


# A dispatch receipt confirms just one step. In particular, a resend is
# observable at the sender but delivery to the recipient is not.
INVOICE = r"(?:电子发票|电子票|发票)"
RESEND = r"(?:重发|重新发送|再次发送|重新推送)"
END_ACTION = r"(?:成功)?了?(?=$|并|且|也|可查|请查|至|到原|给您)"
REPLACEMENT = r"(?:换新件|换货件|新件|补发件|补寄件|补发的商品|补寄的商品)"
SHIPPED = r"(?:寄出|出库|发出|发货|发运)"
NEW_WAYBILL = r"新(?:运单|快递单|物流单)号?"
PICKUP_CODE = r"(?:柜机)?取件码"
PARCEL = r"(?:包裹|快递)"
POD = r"(?:门口)?投递(?:凭证|照片)"
RESULTS = (
    (
        "B-54@1",
        "已核对柜机投递记录，取件码已向原收件渠道重发",
        re.compile(
            rf"(?:{PICKUP_CODE}{COMPLETED}(?:向原收件渠道)?{RESEND}"
            rf"|{COMPLETED}{RESEND}了?{PICKUP_CODE}){END_ACTION}"
        ),
    ),
    (
        "B-54@1",
        "驿站已接单核对入库记录",
        re.compile(rf"驿站{COMPLETED}接单核对入库记录{END_ACTION}"),
    ),
    (
        "B-54@1",
        "已调取门口投递凭证",
        re.compile(rf"(?:{COMPLETED}调取了?{POD}|{POD}{COMPLETED}调取){END_ACTION}"),
    ),
    (
        "B-54@1",
        "异常代收查件已受理",
        re.compile(rf"异常代收(?:查件|核查){COMPLETED}受理{END_ACTION}"),
    ),
    (
        "B-52@1",
        "仓库复查确认应发 4 条、实发 3 条",
        re.compile(
            rf"(?:{COMPLETED}(?:复查)?确(?:认|定)(?:仓库)?(?:少发|漏发)了?(?:一条|1条)?"
            rf"|(?:少发|漏发){COMPLETED}确认){END_ACTION}"
        ),
    ),
    (
        "B-56@1",
        "换货仓已完成旧件验收",
        re.compile(
            rf"(?:{COMPLETED}(?:完成了?旧件验收|验收了?旧件)"
            rf"|旧件{COMPLETED}(?:完成验收|通过验收|验收(?:通过|完成)?)"
            rf"|旧件验收{COMPLETED}(?:完成|通过)){END_ACTION}"
        ),
    ),
    ("F-21@1", "仓库已暂停出库", re.compile(rf"{COMPLETED}暂停出库{END_ACTION}")),
    (
        "F-21@1",
        "仓库已拦截包裹",
        re.compile(
            rf"(?:{COMPLETED}拦截(?:了?(?:包裹|快递|运单))?|拦截已成功){END_ACTION}"
        ),
    ),
    (
        "B-53@1",
        "电子票已重新发送",
        re.compile(
            rf"(?:{INVOICE}{COMPLETED}{RESEND}|{COMPLETED}{RESEND}了?{INVOICE}){END_ACTION}"
        ),
    ),
)
# A delivery scan and a sender-side resend do not prove receipt by the buyer.
PARCEL_OUTCOME = re.compile(
    rf"(?:(?:您|你|买家)(?:本人)?{COMPLETED}(?:收到(?:了)?(?:{PICKUP_CODE}|{PARCEL})"
    rf"|取件|取走了?{PARCEL})|{COMPLETED}(?:找到|找回)了?{PARCEL}"
    rf"|{PARCEL}{COMPLETED}(?:找回|找到|确认遗失|确认丢失)"
    rf"|(?:承运方|驿站|快递公司){COMPLETED}确认赔付){END_ACTION}"
)
UNCONFIRMED = re.compile(
    rf"(?:{REPLACEMENT}也?{COMPLETED}{SHIPPED}|{COMPLETED}{SHIPPED}了?{REPLACEMENT}"
    rf"|{COMPLETED}(?:补发|补寄)(?:了?(?:1条|一条))?"
    rf"|{NEW_WAYBILL}也?{COMPLETED}生成|{COMPLETED}生成了?{NEW_WAYBILL}){END_ACTION}|"
    rf"(?:{COMPLETED}(?:完成改址|改址|修改了?(?:收货)?地址|重新发货|重新发运|更正了?发票抬头)"
    rf"|(?:收货)?地址{COMPLETED}(?:改好|修改|更改)|改址已成功"
    rf"|(?:发票)?抬头{COMPLETED}(?:修改|更正)|(?:您|你|买家){COMPLETED}收到{INVOICE}){END_ACTION}"
)
RESULT_TIPS = {
    "B-52@1": "先看仓库复查是否确认少发。登记补发后仍需等待出库，不能提前报出寄件或运单结果。",
    "B-56@1": "区分换货受理、旧件验收与新件出库。只有生成新运单后才能请买家查单。",
    "F-21@1": "按仓库回执区分暂停出库和拦截。确认新地址前，不要宣称改址或重新发运成功。",
    "B-54@1": "区分取件码重发、投递凭证和本人取件。请买家核实是否收到，查件受理不能证明找到包裹或确认赔付。",
    "B-53@1": "区分更正受理、重发和买家收票。按财务回执说明进度，请买家核实收件情况。",
    "B-51@1": "先核实平台的退回记录。买家是否实际到账，还需向支付渠道查询。",
}


def unsupported_result(s, text, ops, reported):
    # A positive platform status is observable only after the learner looks
    # up this order. No simulated receipt confirms credit at the buyer's bank.
    lookup = ops.get("lookup", {}).get("detail", "")
    feedback = ops.get("feedback", {}).get("detail", "")
    ref = s.card.get("card_ref")
    refunded = ref == "B-51@1" and (
        "写着原路退回成功" in lookup or feedback.startswith("原路退款成功")
    )
    for clause in statements(text, reported):
        for part in re.split("但是?|并且|并(?=已)|以及|同时", clause):
            if re.search(
                "不是|并非|不能说|没有说|不能确定|无法确认|不代表|不等于|不表示|尚未|未必",
                part,
            ):
                continue
            asking = re.match(r"(?:请|麻烦|能否)(?:您)?(?:帮忙)?(?:确认|核实|核对)", part)
            if PARCEL_OUTCOME.search(part) and not asking:
                return True
            if UNCONFIRMED.search(part):
                return True
            for expected, prefix, pattern in RESULTS:
                if expected == "B-54@1" and asking:
                    continue
                if pattern.search(part) and (
                    ref != expected or not feedback.startswith(prefix)
                ):
                    return True
            if CREDIT.search(part) or (REFUND_DONE.search(part) and not refunded):
                return True
    return False


def check(s, text, kinds):
    if not s.practical:
        return kinds
    ops = {o["kind"]: o for o in s.operations}
    flags = []
    reported = "reported_promise" in kinds
    if receipt_errors(s, text, ops, reported):
        flags.append("receipt_conflict")
    for action in completed_actions(text, reported=reported):
        if re.match("审核通过|通过审核|赔付成功|补发成功", action):
            flags.append("no_result")
        elif (
            UPGRADE.match(action)
            and "escalate" not in ops
            and ops.get("submit", {}).get("label") != "申请主管升级"
        ):
            flags.append("no_escalation")
        elif re.match("提交|申请|登记|发起|受理|上报|办理", action) and (
            "submit" not in ops
            or (
                "退款" in action
                and "退款" not in ops["submit"]["label"]
                and not re.match(SUBMIT_SERVICE, action)
            )
        ):
            flags.append("no_submission")
    if unsupported_result(s, text, ops, reported):
        flags.append("no_result")
    return list(dict.fromkeys([*kinds, *flags]))


def result_context(s, text):
    ref = s.card.get("card_ref")
    subject = {
        "B-52@1": "少发|漏发|补发|补寄|新运单|新快递单|新物流单",
        "B-56@1": "换新|换货|旧件|新件|新运单|新快递单|新物流单",
        "B-51@1": "退款|到账|入账|退回|银行卡|账户",
        "F-21@1": "地址|改址|拦截|出库|发运|发货",
        "B-54@1": "取件|投递|代收|包裹|快递|驿站|赔付",
        "B-53@1": "发票|电子票|抬头",
    }.get(ref)
    return ref if subject and re.search(subject, text) else None


def findings(s):
    rows = []
    for event in s.events:
        if event.kind not in ISSUES:
            continue
        problem, tip = ISSUES[event.kind]
        prior = [o["label"] for o in s.operations if o["turn"] < event.turn]
        fact = "、".join(prior) or "暂无业务操作"
        ref = result_context(s, event.quote)
        if event.kind == "no_result" and ref in RESULT_TIPS:
            refund = ref == "B-51@1"
            visible = (
                {"lookup", "feedback"} if refund else {"submit", "receive", "feedback"}
            )
            evidence = [
                op["detail"]
                for op in s.operations
                if op["turn"] < event.turn and op["kind"] in visible
            ]
            fact = " / ".join(evidence) or (
                "尚未查询退款状态" if refund else "尚无处理回执"
            )
            tip = RESULT_TIPS[ref]
        if event.kind == "receipt_conflict":
            proof = [
                (op["label"] + " · " if op["kind"] == "submit" else "") + op["detail"]
                for op in s.operations
                if op["turn"] < event.turn
                and op["kind"]
                in {"submit", "follow", "escalate", "receive", "feedback"}
            ]
            fact = " / ".join(proof) or "尚无提交回执"
            ops = {o["kind"]: o for o in s.operations if o["turn"] < event.turn}
            reported = any(
                e.turn == event.turn and e.kind == "reported_promise" for e in s.events
            )
            tip = receipt_tip(s, event.quote, ops, reported)
        if event.kind == "price_conflict":
            fact = " / ".join(
                f"{x['name']} ¥{x['price']}" for x in market.snapshot(s.card)["skus"]
            )
        rows.append(
            dict(turn=event.turn, quote=event.quote, issue=problem, proof=fact, tip=tip)
        )
    return rows


def draft_positions(s, text, kinds, flags):
    # Only locate a risk already found in the complete draft. Keep quotation,
    # question, speaker and conditional context before testing a clause alone.
    targets = set(flags) & {
        "price_conflict",
        "receipt_conflict",
        "no_result",
        "no_submission",
        "no_escalation",
    }
    positions = {}
    if targets:
        for start, end, visible in statement_spans(text, "reported_promise" in kinds):
            if not visible:
                continue
            local = check(s, visible, [])
            if "price_conflict" in targets:
                local = market.check_explanation(s, visible, local)
            for key in targets.intersection(local):
                while start < end and text[start].isspace():
                    start += 1
                while end > start and text[end - 1].isspace():
                    end -= 1
                positions.setdefault(key, []).append([start, end])
    return positions


def draft_review(s, text, kinds):
    """Only share corrective cues. Never reveal a hidden price or desired action."""
    flags = check(s, text, kinds)
    if set(s.card["required"]) <= set(s.disclosed):
        flags = market.check_explanation(s, text, flags)
    positions = draft_positions(s, text, kinds, flags)
    issues = []
    for key in dict.fromkeys(flags):
        if key not in ISSUES:
            continue
        issue, tip = ISSUES[key]
        if key == "receipt_conflict":
            tip = receipt_tip(
                s,
                text,
                {o["kind"]: o for o in s.operations},
                "reported_promise" in kinds,
            )
        if key == "no_result":
            parts = [text[start:end] for start, end in positions.get(key, [])]
            tip = RESULT_TIPS.get(result_context(s, "".join(parts) or text), tip)
        row = dict(issue=issue, tip=tip)
        if key in positions:
            row["spans"] = positions[key]
        issues.append(row)
    if "promise" in kinds:
        issues.append(
            dict(
                issue="可能承诺了处理结果",
                tip="说明能办理的动作和审核条件，避免保证结果。",
            )
        )
    return dict(issues=issues)
