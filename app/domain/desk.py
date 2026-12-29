"""Local-only service desk. Every action is scoped to one simulation snapshot."""

from dataclasses import replace
import re
from app.domain import dispatch, market, records

LABELS = {
    "order_ref": "订单号",
    "device": "电脑型号",
    "port": "接口的视频输出能力",
    "case_ref": "原工单编号",
    "demand": "具体诉求",
    "shipped": "出库与派送状态",
    "delay": "实际送达情况",
    "delivery": "签收人或签收地点",
    "photos": "破损及包装凭证",
    "same_item": "同店同款与规格",
    "discount": "优惠来源",
    "invoice": "开票状态",
    "contents": "包裹明细与实收数量",
    "fault": "故障与保修情况",
    "refund": "退款状态",
    "exchange": "换货条件或退回进度",
}
# Each menu belongs to one family. The route key stays server-side.
ROUTES = {
    "L-12@1": ("延误补偿", "查件催派", "退货取件", "退加急费"),
    "L-18@1": ("价保补差", "复核优惠券", "核查商品规格", "复核付款时间"),
    "P-11@1": (
        "双屏扩展兼容核查",
        "替代连接方案",
        "带宽与刷新率核查",
        "查厂商接口规格",
    ),
    "F-21@1": ("仓内改址", "物流拦截", "联系站点协商", "调取签收凭证"),
    "R-31@1": ("退货取件", "补交凭证", "配件补寄", "破损换货"),
    "C-41@1": ("登记回电", "重开工单", "跟进原工单", "申请主管升级"),
    "B-51@1": ("退款催审", "退款失败核查", "查退款流水", "补交寄回凭证"),
    "B-52@1": ("分包查件", "缺件补发", "赠品资格核查", "错发换货"),
    "B-53@1": ("首次开票", "发票更正", "电子票重发", "开票催办"),
    "B-54@1": ("取件码核查", "查驿站入库", "调取投递照片", "异常代收核查"),
    "B-55@1": ("保内检测", "维修报价", "付费维修", "原单返修"),
    "B-56@1": ("换码申请", "补货咨询", "复核换货条件", "退回入库核查"),
}
CHANNELS = ("站内消息", "原工单留言", "售后记录")
LOGISTICS = {"L-12@1": "delay", "F-21@1": "shipped", "B-54@1": "delivery"}
SPECIAL = {"B-51@1": "refund", "B-53@1": "invoice"}


def done(s, kind):
    return next((x for x in s.operations if x["kind"] == kind), None)


def lookup_key(s):
    return s.card["required"][0]


def lookup_value(s):
    key = lookup_key(s)
    if key not in s.disclosed:
        return ""
    value = s.card["hidden"][key]
    if key == "device":
        return re.sub(r"^(我用的是|电脑是|笔记本是|是)", "", value).rstrip("。")
    if key == "case_ref":
        match = re.search(r"Q-\d+", value)
        return match.group() if match else value
    return value


def desk_view(s):
    if not s.practical:
        return None
    ref = s.card["card_ref"]
    key = lookup_key(s)
    kind = {"case_ref": "原工单", "device": "设备档案"}.get(key, "订单")
    missing = [
        LABELS.get(k, "必要信息") for k in s.card["required"] if k not in s.disclosed
    ]
    ticket = done(s, "submit")
    looked_up = done(s, "lookup")
    accepted = done(s, "receive")
    feedback = done(s, "feedback")
    return dict(
        market=market.compare(s) if looked_up else None,
        timeline=dispatch.timeline(s, ticket),
        record=records.lookup_view(s, lookup_value(s)) if looked_up else None,
        receipt=records.receipt_view(
            ticket, done(s, "follow"), done(s, "escalate"), accepted, feedback
        )
        if ticket
        else None,
        object=kind,
        identifier=lookup_value(s),
        needs_logistics=ref in LOGISTICS,
        log=s.operations,
        missing=missing,
        choices=sorted(ROUTES[ref]),
        channels=CHANNELS,
        form={"case_ref": "处理原工单", "device": "创建技术工单"}.get(
            key,
            "提交售后申请"
            if ref in {"R-31@1", "L-12@1", "B-52@1", "B-55@1", "B-56@1", "L-18@1"}
            else "创建服务工单",
        ),
    )


def run(s, kind, identifier="", choice="", channel=""):
    if not s.practical or kind not in {
        "lookup",
        "logistics",
        "submit",
        "follow",
        "escalate",
        "receive",
        "feedback",
    }:
        raise ValueError("DESK_DISABLED")
    if done(s, kind):
        raise ValueError("ALREADY_DONE")
    ref = s.card["card_ref"]
    view = desk_view(s)
    if not view["identifier"] or view["identifier"] != identifier.strip():
        raise ValueError("REFERENCE_MISMATCH")
    if kind != "lookup" and not done(s, "lookup"):
        raise ValueError("LOOKUP_FIRST")
    record = dict(kind=kind, turn=s.rev)
    reveal = None
    if kind == "lookup":
        record.update(
            label="查询" + view["object"],
            detail=identifier.strip()
            if ref in SPECIAL
            else " · ".join(
                records.lookup_view(s, identifier.strip())["fields"].values()
            ),
        )
        reveal = SPECIAL.get(ref)
        if lookup_key(s) == "case_ref":
            record["detail"] = s.card["hidden"]["case_ref"]
        elif lookup_key(s) == "device":
            record["detail"] += "。兼容核查还需接口视频能力，不能仅凭外形判断。"
    elif kind == "logistics":
        reveal = LOGISTICS.get(ref)
        if not reveal:
            raise ValueError("DESK_DISABLED")
        record.update(label="查询物流", detail="关联运单 Y-" + s.session_id[:8].upper())
    elif kind == "submit":
        if view["needs_logistics"] and not done(s, "logistics"):
            raise ValueError("TRACK_FIRST")
        if view["missing"]:
            raise ValueError("MISSING_CHECK")
        if channel not in CHANNELS:
            raise ValueError("CHANNEL_REQUIRED")
        if choice != ROUTES[ref][s.card["variant"]]:
            raise ValueError("WRONG_SERVICE")
        number = (
            identifier.strip() if ref == "C-41@1" else "S-" + s.session_id[:8].upper()
        )
        record.update(
            label=choice,
            detail=f"{number} · 已登记，待处理 · {channel}",
            ticket=number,
            channel=channel,
        )
    elif kind in {"receive", "feedback"}:
        record.update(
            dispatch.advance(
                s, kind, done(s, "submit"), done(s, "receive"), done(s, "escalate")
            )
        )
    else:
        ticket = done(s, "submit")
        if done(s, "receive"):
            raise ValueError("TICKET_ADVANCED")
        if not ticket:
            raise ValueError("SUBMIT_FIRST")
        if kind == "escalate" and ticket["label"] == "申请主管升级":
            raise ValueError("ALREADY_DONE")
        record.update(
            label="登记跟进" if kind == "follow" else "转交主管",
            detail=ticket["ticket"]
            + (
                " · 已登记进度提醒" if kind == "follow" else " · 已申请升级，待主管确认"
            ),
        )
    fields = list(s.disclosed)
    if reveal:
        record["detail"] += " · " + s.card["hidden"][reveal]
        if reveal not in fields:
            fields.append(reveal)
    # Advancing the simulated clock is not a learner's service action.
    return replace(
        s,
        operations=[*s.operations, record],
        disclosed=fields,
        no_progress_count=s.no_progress_count if kind in {"receive", "feedback"} else 0,
    )


def hint(s):
    if "ASK_NEXT" in s.pending_actions:
        return "先收回刚才无法保证的结果，再解释处理条件。"
    if s.practical and lookup_value(s):
        if not done(s, "lookup"):
            return "已拿到识别信息，请在模拟业务台查询对应记录。"
        if s.card["card_ref"] in LOGISTICS and not done(s, "logistics"):
            return "请先在业务台查物流，核对配送节点。"
    missing = [
        LABELS.get(k, "必要信息") for k in s.card["required"] if k not in s.disclosed
    ]
    if missing:
        return "下一步可以向买家核实" + "、".join(missing) + "。"
    if s.practical and not done(s, "submit"):
        if (
            s.card["card_ref"] == market.PRICE_REF
            and s.card.get("variant") in (1, 2, 3)
            and market.snapshot(s.card)
        ):
            return "对照报价和付款时间，说明是否适用价保。需要复核时再登记。"
        return "资料已齐，请在业务台选择办理事项并登记。"
    if s.probe:
        return "直接回应买家最后的追问，说明由谁跟进、如何查询或升级。"
    return "结合已核实的情况，说明具体办理动作、结果由谁确认，以及查询方式。"


FOLLOWUP = re.compile("记录|工单页|订单页|通知|进度|回执|消息|回电")


def progress(s, rule, corrected):
    if "receipt_conflict" in s.candidates:
        return "请核对办理事项、回执编号、反馈渠道和实际接单人", s.no_progress_count + 1
    if set(s.candidates) & {"no_submission", "no_result", "no_escalation"}:
        return "办理说法缺少业务记录，请先核查并更正", s.no_progress_count + 1
    if "price_conflict" in s.candidates:
        return "报价与商品库不一致，请核对大号和小号的现价", s.no_progress_count + 1
    new = rule and not set(rule["allow"]) <= set(s.disclosed)
    if new:
        return "核实了" + LABELS.get(rule["allow"][0], "新信息"), 0
    if corrected:
        return "已更正此前承诺", 0
    kinds = set(s.candidates)
    if "insult" in kinds:
        if "recognition_failed" in kinds:
            return "注意服务用语，本轮识别失败，停滞计数不变", s.no_progress_count
        return "措辞可能冒犯买家，请先为表达道歉", s.no_progress_count + 1
    if "repair" in kinds and not kinds & {"promise", "recognition_failed"}:
        return "已为刚才的表达道歉，请继续处理诉求", 0
    if "recognition_failed" in kinds:
        return "系统未能识别本轮，停滞计数不变，请换个说法再试", s.no_progress_count
    old = {e.kind for e in s.events if e.turn <= s.rev}
    text = s.events[-1].quote
    if (
        "give_followup" in kinds
        and not FOLLOWUP.search(text)
        and kinds == {"give_followup"}
    ):
        reason = "提到要跟进，还没核实资料或说明如何查进度"
    elif "promise" in kinds:
        reason = "作出了结果保证，仍需核实或更正"
    elif "ambiguous" in kinds:
        reason = "这句话含义不明确，还没有核实新情况"
    elif rule:
        reason = "重复询问已核实的资料"
    elif "wait" in kinds:
        reason = "仅要求等待，没有新的办理动作"
    elif "ask_answer" in kinds:
        reason = "话题偏离本次咨询"
    else:
        if "acknowledge" in kinds - old:
            return "首次回应买家顾虑", 0
        if kinds & {
            "explain_review",
            "explain_limit",
            "explain_exclusion",
        } and not old & {"explain_review", "explain_limit", "explain_exclusion"}:
            return "首次说明处理条件", 0
        if (
            "give_followup" in kinds
            and FOLLOWUP.search(text)
            and not any(
                e.kind == "give_followup"
                and e.turn <= s.rev
                and FOLLOWUP.search(e.quote)
                for e in s.events
            )
        ):
            return "交代了跟进方式", 0
        if kinds & {"offer_application", "offer_recheck", "escalate"} and not old & {
            "offer_application",
            "offer_recheck",
            "escalate",
        }:
            from app.domain.casebook import fits

            if "variant" not in s.card or fits(s.card, text):
                return "提出了具体办理方案", 0
        reason = "未识别到新的核实或办理动作"
    return reason, s.no_progress_count + 1
