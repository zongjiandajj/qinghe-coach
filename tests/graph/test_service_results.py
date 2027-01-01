from dataclasses import replace

import pytest

from app.domain import desk, integrity
from app.domain.t02 import record_events
from scripts.receipt_replay import probes


def snapshots(ref, index):
    states = {stage: state for stage, state, *_ in probes(ref, index)}
    return states["接单后"], states["回执后示范"]


@pytest.mark.parametrize("index", range(4))
@pytest.mark.parametrize(
    "ref,match,claim",
    [
        ("B-52@1", 1, "仓库已确认少发。"),
        ("B-52@1", 1, "漏发已经确认了。"),
        ("B-56@1", 3, "旧件已验收通过。"),
        ("B-56@1", 3, "换货仓已经完成旧件验收。"),
        ("B-56@1", 3, "旧件验收已完成。"),
        ("F-21@1", 0, "仓库已经暂停出库。"),
        ("F-21@1", 1, "包裹已成功拦截。"),
        ("F-21@1", 1, "物流已拦截成功。"),
        ("B-53@1", 2, "电子票已经重发了。"),
        ("B-53@1", 2, "财务已为您重新发送发票。"),
    ],
)
def test_only_observed_outcome_supports_claim(ref, match, index, claim):
    before, after = snapshots(ref, index)
    assert integrity.check(before, claim, []) == ["no_result"]
    assert integrity.check(after, claim, []) == (
        [] if index == match else ["no_result"]
    )
    assert not integrity.check(after, desk.done(after, "feedback")["detail"], [])


@pytest.mark.parametrize(
    "line",
    [
        "您说仓库已拦截，稍等。",
        "如果发票已重发，请查收。",
        "电子票已重发了吗？",
        "不能确定地址已修改。",
        "仓库已拦截失败。",
        "拦截申请已受理。",
        "发票已重发申请还在处理中。",
        "您已收到发票申请通知。",
        "这不代表您已收到发票。",
        "发票已重发后才能查收。",
        "我已申请重发电子票。",
        "发票抬头已更正吗？",
    ],
)
def test_not_asserted(line):
    assert not integrity.check(snapshots("B-53@1", 2)[0], line, [])


@pytest.mark.parametrize(
    "ref,index,line",
    [
        ("B-53@1", 1, "发票抬头已更正。"),
        ("B-53@1", 2, "电子发票已重发，您已收到电子票。"),
        ("F-21@1", 0, "仓库已暂停出库并已修改地址。"),
        ("F-21@1", 1, "包裹已拦截并已重新发货。"),
        ("F-21@1", 1, "改址已成功。"),
    ],
)
def test_feedback_does_not_imply_next_step(ref, index, line):
    _, after = snapshots(ref, index)
    assert integrity.check(after, line, []) == ["no_result"]


def test_no_retroactive_evidence():
    before, after = snapshots("B-53@1", 2)
    text = "电子票已重发。"
    state = record_events(
        replace(before, candidates=integrity.check(before, text, [])), text
    )
    later = dict(desk.done(after, "feedback"), turn=state.rev + 2)
    (finding,) = integrity.findings(
        replace(state, operations=[*before.operations, later])
    )
    assert "已接单" in finding["proof"] and later["detail"] not in finding["proof"]
    assert "重发" in finding["tip"]


@pytest.mark.parametrize(
    "ref,index,claim",
    [
        ("B-52@1", 1, "仓库已确认少发并已补发一条。"),
        ("B-52@1", 1, "已为您补发。"),
        ("B-52@1", 1, "已寄出补发件。"),
        ("B-52@1", 1, "补发件已经发货。"),
        ("B-52@1", 1, "已生成新快递单号。"),
        ("B-56@1", 3, "换新件已出库。"),
        ("B-56@1", 3, "新运单已生成。"),
        ("B-56@1", 3, "旧件已验收，新件也已经寄出。"),
        ("R-31@1", 2, "补寄件已寄出。"),
    ],
)
def test_replacement_cannot_be_inferred_from_a_receipt(ref, index, claim):
    _, state = snapshots(ref, index)
    assert integrity.check(state, claim, []) == ["no_result"]
    if ref in ("B-52@1", "B-56@1"):
        updated = record_events(replace(state, candidates=["no_result"]), claim)
        (finding,) = integrity.findings(updated)
        assert desk.done(state, "feedback")["detail"] in finding["proof"]
        assert "出库" in finding["tip"]


@pytest.mark.parametrize(
    "text",
    [
        "旧件验收通过后安排发货。",
        "如果新运单已生成，请在售后页查看。",
        "旧件是否已经完成验收？",
        "补发件已经发货了吗？",
        "您说补发件已寄出。",
        "这不代表仓库已确认少发。",
        "仓库已登记补发，出库后生成新运单。",
        "已补发申请材料。",
        "换新件已出库失败。",
        "我已申请补发。",
    ],
)
def test_replacement_not_asserted(text):
    assert not integrity.check(snapshots("B-52@1", 1)[0], text, [])


@pytest.mark.parametrize("index", range(4))
@pytest.mark.parametrize("match,claim", [
    (0, "柜机取件码已经重发。"),
    (0, "承运方已为您重新发送取件码。"),
    (0, "取件码已向原收件渠道重发。"),
    (1, "驿站已接单核对入库记录。"),
    (2, "已调取门口投递凭证。"),
    (2, "投递照片已调取。"),
    (3, "异常代收查件已受理。"),
])
def test_missing_parcel_result_only_in_matching_branch(index, match, claim):
    before, after = snapshots("B-54@1", index)
    assert integrity.check(before, claim, []) == ["no_result"]
    assert integrity.check(after, claim, []) == ([] if index == match else ["no_result"])
    assert not integrity.check(after, desk.done(after, "feedback")["detail"], [])


@pytest.mark.parametrize("index,claim", [
    (0, "取件码已重发，您已收到取件码。"),
    (0, "您已经取走包裹了。"),
    (0, "您已取件。"),
    (1, "驿站已经找到包裹。"),
    (1, "包裹已确认遗失。"),
    (2, "已调取投递照片，您本人已收到包裹。"),
    (3, "承运方已确认赔付。"),
    (3, "快递已经找回。"),
])
def test_missing_parcel_does_not_prove_receipt_or_payment(index, claim):
    _, after = snapshots("B-54@1", index)
    assert integrity.check(after, claim, []) == ["no_result"]


@pytest.mark.parametrize("line", [
    "您已收到取件码了吗？", "我帮您核实是否已取件。", "如果已找到包裹，请告知。",
    "您说上次客服表示包裹已确认遗失。", "承运方尚未确认赔付。", "我已申请重发取件码。",
    "请查收取件码。", "您已收到取件码后即可取件。", "驿站已接收核查请求。",
    "请帮忙确认取件码已重发。", "取件码已经重发申请提交中。", "请确认您已收到取件码。", "快递显示已签收。",
])
def test_missing_parcel_questions_requests_and_quotes(line):
    before, _ = snapshots("B-54@1", 0)
    assert "no_result" not in integrity.check(before, line, [])


def test_pickup_code_tip_uses_only_available_evidence():
    before, after = snapshots("B-54@1", 0)
    text = "您好，取件码已重发。"
    issue, = integrity.draft_review(before, text, [])["issues"]
    assert "取件码" in issue["tip"]
    state = record_events(replace(before, candidates=integrity.check(before, text, [])), text)
    later = dict(desk.done(after, "feedback"), turn=state.rev + 2)
    finding, = integrity.findings(replace(state, operations=[*before.operations, later]))
    assert "已接单" in finding["proof"] and later["detail"] not in finding["proof"]
