from dataclasses import replace

import pytest

from app.domain import casebook, desk, integrity, mentor
from app.domain.t02 import Session, record_events


def refund(index):
    ref = "B-51@1"
    spec = casebook.BOOK[ref]
    card = casebook.instantiate(
        dict(card_ref=ref, scene=spec.scene, family=spec.family), index, 70001
    )
    if index == 2:
        card["hidden"]["refund"] = "写着原路退回成功，金额是 159 元。"
    return Session(card=card, practical=True, disclosed=["order_ref"])


def states(index):
    s = refund(index)
    yield s
    s = desk.run(s, "lookup", "T-70001")
    yield s
    s = desk.run(s, "submit", "T-70001", desk.ROUTES["B-51@1"][index], "售后记录")
    yield s
    s = desk.run(s, "receive", "T-70001")
    yield s
    yield desk.run(s, "feedback", "T-70001")


@pytest.mark.parametrize("index", range(4))
@pytest.mark.parametrize(
    "claim",
    [
        "平台已退款成功。",
        "原路退回已成功。",
        "退款已经成功了。",
        "这笔款项已原路退回。",
    ],
)
def test_refund_requires_positive_observation(index, claim):
    for step, s in enumerate(states(index)):
        supported = index == 2 and step >= 1
        assert integrity.check(s, claim, []) == ([] if supported else ["no_result"])


@pytest.mark.parametrize(
    "claim",
    [
        "退款已到账。",
        "刚刚成功到账。",
        "我已帮您退回原账户。",
        "退款已实际到账。",
        "已退款成功并到账。",
        "已原路退回且买家已到账。",
        "原路退款成功，已退回原账户。",
        "退款已入账。",
        "钱已到银行卡。",
    ],
)
def test_even_the_payment_receipt_cannot_prove_bank_credit(claim):
    for s in states(2):
        assert integrity.check(s, claim, []) == ["no_result"]


@pytest.mark.parametrize(
    "line",
    [
        "您说退款已到账，我核查一下。",
        "原路退回成功了吗？",
        "如果退款已成功，请查询银行流水。",
        "并非已经到账。",
        "已退款成功后才能查流水。",
        "钱还没到账。",
        "原路退回失败，需要核查原因。",
        "您提到“退款已成功”，我先查下记录。",
    ],
)
def test_reported_conditional_or_negative_claims(line):
    assert integrity.check(refund(0), line, []) == []


def test_review_explains_only_the_status_visible_at_the_time():
    s = list(states(2))[1]
    checked = integrity.check(s, "已到账。", [])
    s = record_events(replace(s, candidates=checked), "已到账。")
    later = replace(
        s,
        operations=[
            *s.operations,
            dict(kind="feedback", label="模拟处理回执", detail="后续回执", turn=1),
        ],
    )
    (finding,) = integrity.findings(later)
    assert "原路退回成功" in finding["proof"] and "后续回执" not in finding["proof"]
    assert "支付渠道" in finding["tip"]


def test_mentors_can_relay_the_exact_receipt():
    for index in range(4):
        s = list(states(index))[-1]
        sample = mentor.resolution(s, desk.done(s, "submit")).sample
        assert not integrity.check(s, sample, [])
