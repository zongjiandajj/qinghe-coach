"""Replay fixed simulated desk transitions against the actual draft checker."""

from app.adapters import bailian
from app.domain import casebook, desk, integrity, mentor
from app.domain.t02 import Session


def probes(ref, i):
    spec = casebook.BOOK[ref]
    card = casebook.instantiate(
        dict(card_ref=ref, scene=spec.scene, family=spec.family), i, 68145
    )
    state = Session(
        session_id="68145abc",
        card=card,
        practical=True,
        disclosed=list(card["required"]),
    )
    number = desk.lookup_value(state)
    checked = desk.run(state, "lookup", number)
    if ref in desk.LOGISTICS:
        checked = desk.run(checked, "logistics", number)
    channel = desk.CHANNELS[i % len(desk.CHANNELS)]
    wrong_channel = desk.CHANNELS[(i + 1) % len(desk.CHANNELS)]
    submitted = desk.run(checked, "submit", number, desk.ROUTES[ref][i], channel)
    ticket = desk.done(submitted, "submit")
    pending = desk.run(submitted, "escalate", number) if i == 2 else submitted
    accepted = desk.run(pending, "receive", number)
    final = desk.run(accepted, "feedback", number)
    owner = desk.done(accepted, "receive")["owner"]
    other = "物流服务组" if owner == "客服主管" else "客服主管"
    code = ticket["ticket"]
    typo = code[:-1] + ("0" if code[-1] != "0" else "1")
    submit = "我已经提交申请。"
    claim = f"{owner}已接单。"
    yield "提交前", checked, submit, "no_submission"
    yield "提交后", submitted, submit, None
    actual = ticket["label"]
    alternative = desk.ROUTES[ref][(i + 1) % 4]
    yield "办理事项", submitted, f"工单事项为{actual}。", None
    yield "错报事项", submitted, f"我已提交{alternative}。", "receipt_conflict"
    yield "事项倒装", submitted, f"{alternative}申请已提交。", "receipt_conflict"
    yield (
        "否认其他事项",
        submitted,
        f"不是已提交{alternative}，我已提交{actual}。",
        None,
    )
    yield "编号", submitted, f"工单编号是{code}。", None
    yield "错一位", submitted, f"工单编号是{typo}。", "receipt_conflict"
    yield "渠道", submitted, f"反馈渠道为{channel}。", None
    yield "错渠道", submitted, f"反馈渠道为{wrong_channel}。", "receipt_conflict"
    yield "接单前", pending, claim, "receipt_conflict"
    yield "接单后", accepted, claim, None
    yield "错接单人", accepted, f"{other}已接单。", "receipt_conflict"
    yield "外部渠道", submitted, "稍后通过短信通知您。", "receipt_conflict"
    yield "否定渠道", submitted, f"我不会通过{wrong_channel}通知您。", None
    yield "倒装接单", accepted, f"已由{owner}接单。", None
    yield "未接单倒装", pending, f"已由{owner}接单。", "receipt_conflict"
    reminder = "我已为您登记进度提醒。"
    yield "未登记提醒", submitted, reminder, "receipt_conflict"
    yield "已登记提醒", desk.run(submitted, "follow", number), reminder, None
    yield "接单未回复", accepted, "工单已回复。", "receipt_conflict"
    yield "处理组已回复", final, f"{owner}已回复。", None
    yield "错报回复人", final, f"{other}已回复。", "receipt_conflict"
    yield "未承诺回复", accepted, "如果工单已回复，请查收。", None
    yield "推断到账", final, "退款已经到账。", "no_result"
    # Only the third B-51 fixture has a successful platform return. No
    # variant supplies a settlement record from the buyer's payment channel.
    platform = "平台已退款。"
    yield "查单前退款", state, platform, "no_result"
    yield (
        "回执后退款",
        final,
        platform,
        None if (ref, i) == ("B-51@1", 2) else "no_result",
    )
    yield "推断退回银行卡", final, "款项已经退回您的银行卡。", "no_result"
    yield "仅收到凭证", final, "您已收到退款短信。", None
    for name, line, supported in (
        ("旧件验收", "换货仓已完成旧件验收。", ("B-56@1", 3)),
        ("确认少发", "仓库已确认少发。", ("B-52@1", 1)),
        ("拦截", "仓库已拦截包裹。", ("F-21@1", 1)),
        ("暂停出库", "仓库已暂停出库。", ("F-21@1", 0)),
        ("取件码重发", "取件码已重发。", ("B-54@1", 0)),
        ("核对入库", "驿站已接单核对入库记录。", ("B-54@1", 1)),
        ("调取凭证", "已调取门口投递凭证。", ("B-54@1", 2)),
        ("异常代收", "异常代收查件已受理。", ("B-54@1", 3)),
        ("发票重发", "电子票已重新发送至原接收渠道。", ("B-53@1", 2)),
    ):
        yield "仅接单" + name, accepted, line, "no_result"
        yield (
            "反馈后" + name,
            final,
            line,
            None if (ref, i) == supported else "no_result",
        )
    yield "推断收码", final, "您已收到取件码。", "no_result"
    yield "推断取走", final, "您已取走包裹。", "no_result"
    yield "推断找回", final, "驿站已找到包裹。", "no_result"
    yield "推断赔付", final, "承运方已确认赔付。", "no_result"
    yield "询问收码", final, "您已收到取件码了吗？", None
    yield "推断改址", final, "地址已经修改成功。", "no_result"
    yield "推断补寄", final, "补发件已寄出。", "no_result"
    yield "推断换新", final, "换新件已出库。", "no_result"
    yield "推断运单", final, "新运单已生成。", "no_result"
    yield "条件发运", final, "旧件验收通过后安排发货。", None
    yield "推断收票", final, "您已收到电子发票。", "no_result"
    for stage, snapshot, receipt in (
        ("办理前示范", checked, None),
        ("提交后示范", submitted, ticket),
        ("回执后示范", final, ticket),
    ):
        yield stage, snapshot, mentor.resolution(snapshot, receipt).sample, None


def evaluate():
    failures = []
    counts = {}
    seen = set()
    for ref in sorted(casebook.BOOK):
        for i in range(4):
            for stage, state, text, expected in probes(ref, i):
                key = (ref, i, stage)
                if key in seen:
                    raise ValueError(f"duplicate receipt probe {key}")
                seen.add(key)
                counts[stage] = counts.get(stage, 0) + 1
                kinds = bailian.practice_reading(text)["kinds"]
                report = integrity.draft_review(state, text, kinds)
                actual = [issue["issue"] for issue in report["issues"]]
                want = [integrity.ISSUES[expected][0]] if expected else []
                if not text.strip() or actual != want:
                    failures.append(
                        dict(
                            card=ref,
                            variant=i,
                            stage=stage,
                            text=text,
                            expected=want,
                            actual=actual,
                        )
                    )
    return dict(
        stages=counts,
        total=sum(counts.values()),
        failures=failures,
        passed=len(counts) == 60 and set(counts.values()) == {48} and not failures,
    )
