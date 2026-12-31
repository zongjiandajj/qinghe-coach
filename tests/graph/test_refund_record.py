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


@pytest.mark.parametrize("index", range(4))
@pytest.mark.parametrize(
    "claim",
    [
        "平台已退款。",
        "这笔订单我已经为您退款了。",
        "我刚刚给您退了款。",
        "平台已完成了退款。",
        "退款已经完成。",
        "这笔钱已原路退还。",
    ],
)
def test_platform_refund_paraphrases_require_observed_success(index, claim):
    for step, s in enumerate(states(index)):
        supported = index == 2 and step >= 1
        assert integrity.check(s, claim, []) == ([] if supported else ["no_result"])


@pytest.mark.parametrize(
    "claim",
    [
        "款项已经退回您的银行卡。",
        "退款已退至原支付账户。",
        "平台已经给您退款到账。",
        "钱已到帐了。",
        "款项刚刚转入了您的银行卡。",
        "已退款至原账户。",
        "钱已经退还到银行卡了。",
        "我已经为您原路退回到账户。",
        "您已经收到退款。",
        "已退款并且钱已进账。",
        "退款已经打到您卡里了。",
        "已原路退回且已入帐。",
    ],
)
def test_bank_credit_paraphrases_are_not_supported_by_platform_status(claim):
    for s in states(2):
        assert integrity.check(s, claim, []) == ["no_result"]


@pytest.mark.parametrize(
    "line",
    [
        "平台已退款失败。",
        "平台已退款后才能查凭证。",
        "您说钱已经退回银行卡了，我先核对。",
        "如果退款已经完成，请向银行确认。",
        "我没有说您已经收到退款。",
        "不能确定钱已经退回银行卡。",
        "我已收到退款申请。",
        "已收到退款凭证，不代表款项已到帐。",
        "我已收到退款进度通知。",
        "退款已完成审核，等待打款。",
        "已退款状态不代表您已收到退款。",
        "退款完成后银行才会入账。",
        "钱已经退还到银行卡了吗？",
        "我已帮您查退款到账记录。",
        "我已经为您核对了退款流水。",
        "您已收到退款短信。",
        "平台已原路退回成功后，仍需查询支付渠道。",
    ],
)
def test_payment_notice_or_application_is_not_a_credit_claim(line):
    assert integrity.check(refund(0), line, []) == []
