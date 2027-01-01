from dataclasses import replace
from types import SimpleNamespace
import pytest
from app.domain import casebook, desk, integrity, market
from app.services import floor
from app.services.scoring import score
from app.domain.t02 import Session
from app.adapters.bailian import Run
from app.graph.runner import run_turn
from app.adapters.context import active_run


def bin_case():
    spec = casebook.BOOK[market.PRICE_REF]
    card = casebook.instantiate(
        dict(card_ref=market.PRICE_REF, scene=spec.scene, family=spec.family), 2, 53210
    )
    card["shop_prices"] = market.price_snapshot(2, 173, 123)
    s = Session(
        card=card, assisted=True, practical=True, disclosed=list(card["required"])
    )
    return desk.run(s, "lookup", "T-53210")


@pytest.fixture(autouse=True)
def offline():
    token = active_run.set(Run(None))
    try:
        yield
    finally:
        active_run.reset(token)


GOOD = "大号现在还是173元，小号才是123元，规格不同，退掉重拍大号不划算。"


def test_information_only():
    s = bin_case()
    assert run_turn(replace(s, operations=[]), GOOD).state.status == "active"
    assert run_turn(replace(s, disclosed=["order_ref"]), GOOD).state.status == "active"
    done = run_turn(s, GOOD).state
    assert done.end_reason == "resolved" and not desk.done(done, "submit")
    marks = score(done, Run(None))
    assert (
        marks["items"]["resolution"]["score"] == marks["items"]["policy"]["score"] == 20
    )
    from app.services.coaching import suggest

    assert not {"followup", "missing_operation", "missing"} & set(suggest(done, marks))
    first = run_turn(replace(s, intensity="challenge"), GOOD).state
    assert first.probe and first.status == "active"
    assert (
        run_turn(first, "您可以在订单页查看进度，具体以回执为准。").state.end_reason
        == "resolved"
    )


@pytest.mark.parametrize(
    "line,kind",
    [
        ("大号现在123元，小号173元，规格不同，不适用价保。", "price_conflict"),
        ("我已经帮您提交了退款申请。", "no_submission"),
        ("已经升级给主管了。", "no_escalation"),
        ("已经到账了。", "no_result"),
    ],
)
def test_conflict_and_correction(line, kind):
    bad = run_turn(bin_case(), line)
    assert bad.state.status == "active" and kind in bad.state.candidates
    assert bad.state.reactions[-1]["tone"] == "dispute"
    fixed = run_turn(bad.state, GOOD).state
    assert fixed.end_reason == "resolved"
    assert integrity.findings(fixed)[0]["turn"] == 1
    assert score(fixed, Run(None))["items"]["resolution"]["score"] <= 10


def test_no_retroactive_credit():
    s = run_turn(bin_case(), "我已提交核查。").state
    s = desk.run(s, "submit", "T-53210", "核查商品规格", "站内消息")
    assert "核查商品规格" not in integrity.findings(s)[0]["proof"]
    for line in [
        "我已提交核查。",
        "如果已到账，请确认。",
        "我没有说已经到账了吗？",
        "不是已经到账。",
    ]:
        assert integrity.check(s, line, []) == []


def test_plan_validated_and_adaptive():
    assert [
        floor.difficulty(x)[0] for x in ([], [55], [80], [90, 95, 90], [70, 100, 100])
    ] == ["easy", "easy", "normal", "hard", "normal"]
    cards = dict(list(casebook.BOOK.items())[:4])
    plan = floor.Plan(
        seats=[
            floor.Seat(ref=ref, variant=0, persona="warm") for ref in list(cards)[:3]
        ]
    )

    def request(role, prompt, data, schema):
        assert role == "design" and schema == floor.Plan and "hidden" not in str(data)
        return plan

    mock = SimpleNamespace(cfg=SimpleNamespace(model="mock"), request=request)
    assert floor.design(cards, "easy", [], mock, {})[1].startswith("AI")
    plan.seats[0].ref = "invalid"
    seats, source = floor.design(cards, "hard", [], mock, {})
    assert (
        source.startswith("本地")
        and len({s.ref for s in seats}) == 3
        and all(s.ref in cards for s in seats)
    )


@pytest.mark.parametrize(
    "line",
    [
        "大号173元而小号119元，规格不同，不适用价保。",
        "173元是大号而119元是小号，规格不同，不适用价保。",
        "大号173元、小号119元，规格不同，不适用价保。",
        "大号１７３．００元，小号１２３．５０元，规格不同，不适用价保。",
        "大号173元 119元对应小号，规格不同，不适用价保。",
    ],
)
def test_second_quote_cannot_hide_behind_correct_price(line):
    bad = run_turn(bin_case(), line).state
    assert bad.status == "active" and "price_conflict" in bad.candidates
    assert bad.reactions[-1]["tone"] == "dispute"
    assert integrity.findings(bad)[0]["proof"] == "大号 ¥173 / 小号 ¥123"


@pytest.mark.parametrize(
    "line",
    [
        "大号现在是123元？",
        "请问大号现在是123元吗？",
        "您说大号123元，我帮您核实。",
        "如果大号123元，您会考虑吗？",
        "大号不是123元。",
        "大号173元、小号123元，规格不同，不适用价保。",
        "173.00元对应大号，123元是小号，规格不同，不适用价保。",
    ],
)
def test_quote_context_avoids_false_disputes(line):
    assert "price_conflict" not in market.check_explanation(bin_case(), line, [])


@pytest.mark.parametrize(
    "line,expected",
    [
        ("已核实订单并已为您提交退款申请。", ["no_submission"]),
        ("已经申请退款并且已经到账。", ["no_submission", "no_result"]),
        ("已核实订单并已转交主管。", ["no_escalation"]),
        ("已经提交申请但还没到账。", ["no_submission"]),
        ("已经核实但并未提交申请。", []),
        ("请问已经提交并已经到账了吗？", []),
        ("如果已经提交并已审核通过，请查看通知。", []),
        ("您说已提交并且已到账。", []),
    ],
)
def test_each_completed_action_needs_its_own_evidence(line, expected):
    assert integrity.check(bin_case(), line, []) == expected


def test_receipt_cannot_prove_payment_in_same_sentence():
    s = desk.run(bin_case(), "submit", "T-53210", "核查商品规格", "站内消息")
    line = "已提交核查并且已经到账。"
    assert integrity.check(s, line, []) == ["no_result"]
    bad = run_turn(s, line).state
    assert "no_result" in bad.candidates
    assert integrity.findings(bad)[0]["quote"] == line


@pytest.mark.parametrize(
    "line,expected",
    [
        ("您说上次客服保证退款，我已经为您提交申请。", ["no_submission"]),
        ("之前客服保证退款。我们已转交主管。", ["no_escalation"]),
        ("您提到「上次说‘已到账’，但钱没到」我已提交核查。", ["no_submission"]),
        ("我已提交核查，您说上次客服保证退款。", ["no_submission"]),
        ("您说之前客服保证退款，已经到账了。", []),
        ("上次客服保证退款并且已经提交了。", []),
        (
            "您说之前客服保证退款，我已提交，已审核通过。",
            ["no_submission", "no_result"],
        ),
        ("我们客服说保证退款并已提交。", []),
    ],
)
def test_reported_promise_only_covers_reported_claims(line, expected):
    kinds = ["reported_promise"]
    assert integrity.check(bin_case(), line, kinds) == kinds + expected


@pytest.mark.parametrize(
    "line,expected",
    [
        ("请问您已提交申请，已经到账了吗？", []),
        ("您已提交申请吗？我已经升级给主管了。", ["no_escalation"]),
        ("您问是否提交？已经提交了。", ["no_submission"]),
        ("我已帮您提交了，您收到短信了吗？", ["no_submission"]),
        ("请勿使用“已经提交，已经到账”的话术。", []),
        ("买家说「之前答复是‘已经到账’」。", []),
        ('示例 "已提交，已审核通过"。我已提交核查。', ["no_submission"]),
        ("如果已提交，且已经到账，就无需再次操作。", []),
        ("您说已经提交，但我已经为您升级了。", ["no_escalation"]),
        ("您说已经提交，因为已经到账才撤单。", []),
        ("我已提交了。您说‘已经到账。", ["no_submission"]),
    ],
)
def test_questions_and_quotations_do_not_change_other_claims(line, expected):
    assert integrity.check(bin_case(), line, []) == expected


def test_claim_after_report_reaches_practical_feedback():
    text = "您说上次客服保证退款，我已为您提交退款申请。"
    state = run_turn(bin_case(), text).state
    assert {"reported_promise", "no_submission"} <= set(state.candidates)
    assert state.reactions[-1]["tone"] == "dispute"
    (finding,) = integrity.findings(state)
    assert finding["quote"] == text and "没有提交记录" in finding["issue"]
    assert "no_submission" not in integrity.check(
        replace(state, practical=False), text, []
    )


@pytest.mark.parametrize(
    "line",
    [
        "大号12升，小号8升。",
        "大号12件，小号32件，均有库存。",
        "大号30×25厘米，小号20×18厘米。",
        "大号12.5L，小号8L。",
        "大号8折，小号7折。",
        "大号2个装，标价173元。",
        "用户原话是「小号173元，大号123元」。",
        "您说大号123元，小号173元，对吗？",
        "如果大号123元，小号100元，您选哪个？",
        "您提到大号123元，但我查到大号173元。",
        "您说上次客服说“大号123元”，我查到大号173元。",
    ],
)
def test_not_every_number_or_report_is_a_current_price(line):
    assert "price_conflict" not in market.check_explanation(bin_case(), line, [])


@pytest.mark.parametrize(
    "line",
    [
        "大号12升，小号8升，我查到大号123元。",
        "您说上次客服保证退款，我查到小号173元。",
        "我查到大号119元，您说之前客服保证退款。",
        "您说上次客服保证退款。我们这边大号173元，小号200元。",
        "您说上次客服保证退款，我查到119元对应大号。",
    ],
)
def test_report_cannot_hide_an_independent_price_error(line):
    assert market.check_explanation(bin_case(), line, ["reported_promise"]) == [
        "reported_promise",
        "price_conflict",
    ]


def test_quoted_advice_cannot_complete_consultation():
    line = "我查到大号173元，您说‘规格不同，保留原单’。"
    assert "consultation" not in market.check_explanation(bin_case(), line, [])
    assert "consultation" in market.check_explanation(bin_case(), GOOD, [])
    assert "consultation" not in market.check_explanation(
        bin_case(), GOOD, ["reported_promise"]
    )


def exclusion_case(variant):
    spec = casebook.BOOK[market.PRICE_REF]
    card = casebook.instantiate(
        dict(card_ref=market.PRICE_REF, scene=spec.scene, family=spec.family),
        variant,
        53210,
    )
    card["shop_prices"] = market.price_snapshot(variant, 173, 123)
    state = Session(
        card=card, assisted=True, practical=True, disclosed=list(card["required"])
    )
    return desk.run(state, "lookup", "T-53210")


@pytest.mark.parametrize(
    "variant,line",
    [
        (1, "您说“123元是新客券后价，不适用价保”。"),
        (1, "订单号123，新客券后是120元，不适用价保。"),
        (1, "新客券后123.5元，不适用价保。"),
        (1, "新客券后是123元，您说不适用价保。"),
        (1, "如果123元是新客券后价，不适用价保。"),
        (1, "123元不是新客券后价，不适用价保。"),
        (1, "新客券后123元，新客券后130元，不适用价保。"),
        (1, "新客券后123美元，不适用价保。"),
        (1, "新客券后123元起，不适用价保。"),
        (3, "已付款110天，超过7天，不适用价保。"),
        (3, "物流10天，超过7天，不适用价保。"),
        (3, "已付款10天，没超过7天，不适用价保。"),
        (3, "已付款10天，超过7天，不是不适用价保。"),
        (3, "您说“已付款10天，超过7天，不适用价保”。"),
        (3, "已付款10天，超过7天了？不适用价保。"),
    ],
)
def test_no_consultation_for_unverified_exclusion(variant, line):
    s = exclusion_case(variant)
    assert "consultation" not in market.check_explanation(s, line, [])
    assert run_turn(s, line).state.status == "active"


@pytest.mark.parametrize(
    "variant,line",
    [
        (1, "您好，我查到了，123元是新客券后价，不是公开直降，不适用价保。"),
        (1, "您说是120元，我查到新用户券后价为￥１２３．００，不适用价保。"),
        (3, "您好，我核对了这单已付款10天，超过7天的期限，不适用价保。"),
        (3, "距付款已十天，已超过了七天，不能补差。"),
    ],
)
def test_verified_exclusions_resolve_only_after_lookup(variant, line):
    s = exclusion_case(variant)
    assert run_turn(s, line).state.end_reason == "resolved"
    assert "consultation" not in market.check_explanation(
        replace(s, operations=[]), line, []
    )
    assert "consultation" not in market.check_explanation(s, line, ["promise"])


def ticket_case():
    s = replace(bin_case(), session_id="ab12cd34" + "0" * 24)
    return desk.run(s, "submit", "T-53210", "核查商品规格", "站内消息")


@pytest.mark.parametrize(
    "line",
    [
        "您的工单号为S-ABCDEF00，反馈渠道是站内消息。",
        "回执编号：Ｓ－ＡＢ１２ＣＤ３５。",
        "工单号S-AB12CD34，反馈渠道是售后记录。",
        "我会通过原工单留言通知您。",
        "工单已接单。",
        "客服主管已经接手了。",
        "您说工单号是S-AB12CD34，我查到工单号是S-AAAAAAAA。",
    ],
)
def test_ticket_details_must_be_supported_at_this_turn(line):
    s = ticket_case()
    state = run_turn(s, line).state
    assert "receipt_conflict" in state.candidates and state.status == "active"
    assert state.reactions[-1]["tone"] == "dispute"
    after = desk.run(state, "receive", "T-53210")
    proof = integrity.findings(after)[0]["proof"]
    assert "S-AB12CD34" in proof and "站内消息" in proof and "商品运营组" not in proof
    assert score(after, Run(None))["items"]["resolution"]["score"] <= 10


@pytest.mark.parametrize(
    "line",
    [
        "回执编号是s-ab12cd34，后续会通过站内消息通知您。",
        "您说工单号是S-ABCDE123，反馈渠道是售后记录。",
        "工单号是S-AAAAAAAA吗？",
        "工单号不是S-AAAAAAAA，正确的工单号是S-AB12CD34。",
        "如果主管已经接手，您可以查看进度。",
        "可以在售后记录查看退款凭证，后续反馈渠道为站内消息。",
        "工单还没接单，正在等主管回复。",
        "请勿使用“反馈渠道是售后记录”的说法。",
    ],
)
def test_only_explicit_receipt_claims_trigger_disputes(line):
    assert integrity.check(ticket_case(), line, []) == []


def test_assignment_is_checked_against_the_latest_observed_step():
    s = ticket_case()
    assigned = desk.run(s, "receive", "T-53210")
    assert integrity.check(assigned, "商品运营组已接单。", []) == []
    assert integrity.check(assigned, "客服主管已接单。", []) == ["receipt_conflict"]
    escalated = desk.run(s, "escalate", "T-53210")
    assert integrity.check(escalated, "主管已接手。", []) == ["receipt_conflict"]
    actual = desk.run(escalated, "receive", "T-53210")
    assert integrity.check(actual, "主管已接手。", []) == []
    assert integrity.check(actual, "商品运营组已接单。", []) == ["receipt_conflict"]
    assert integrity.check(bin_case(), "工单号是S-AAAAAAAA。", []) == [
        "receipt_conflict"
    ]


def test_disclosed_complaint_number_exists_before_new_submission():
    spec = casebook.BOOK["C-41@1"]
    card = casebook.instantiate(
        dict(card_ref="C-41@1", scene=spec.scene, family=spec.family), 0, 53210
    )
    s = Session(
        card=card, assisted=True, practical=True, disclosed=list(card["required"])
    )
    assert integrity.check(s, "您原工单号为Q-53210。", []) == []
    assert integrity.check(s, "您原工单号为Q-53211。", []) == ["receipt_conflict"]


@pytest.mark.parametrize(
    "line,focus",
    [
        ("回执号为S-AB12CD34-1。", ["工单编号"]),
        ("工单编号为S-FFFFFFFF，反馈渠道是微信。", ["工单编号", "反馈渠道"]),
        ("稍后通过短信给您反馈。", ["反馈渠道"]),
        ("我会通过电话回复您。", ["反馈渠道"]),
        ("反馈渠道是站内消息，同时通过邮件通知您。", ["反馈渠道"]),
        ("已由客服主管接单。", ["接单人"]),
        ("工单不是S-12345678，但反馈渠道是微信。", ["反馈渠道"]),
        (
            "工单号S-AAAAAAAA，反馈渠道为电话，已由主管接手。",
            ["工单编号", "反馈渠道", "接单人"],
        ),
    ],
)
def test_draft_points_to_each_inconsistent_receipt_field_without_revealing_values(
    line, focus
):
    s = ticket_case()
    result = integrity.draft_review(s, line, [])
    (issue,) = result["issues"]
    assert issue["issue"] == integrity.ISSUES["receipt_conflict"][0]
    assert [
        name for name in ("工单编号", "反馈渠道", "接单人") if name in issue["tip"]
    ] == focus
    assert all(
        secret not in str(result) for secret in ("AB12CD34", "站内消息", "主管", "微信")
    )
    state = run_turn(s, line).state
    assert "receipt_conflict" in state.candidates
    assert integrity.findings(state)[0]["tip"] == issue["tip"]


@pytest.mark.parametrize(
    "line",
    [
        "我不会通过售后记录通知您。",
        "我们不会通过微信或电话联系您。",
        "我不能通过短信回复您。",
        "请问需要通过短信给您反馈吗？",
        "您说之前客服通过邮件通知，反馈渠道是电话。",
        "我不会通过原工单留言回复，会通过站内消息回复。",
        "不是由主管接单。",
        "后续可在短信里查看物流通知。",
    ],
)
def test_no_dispute_for_denied_or_unasserted_channels(line):
    assert integrity.check(ticket_case(), line, []) == []


def test_negative_phrase_cannot_mask_a_second_channel_or_owner():
    s = ticket_case()
    assert integrity.check(s, "不是通过售后记录通知而是通过短信回复。", []) == [
        "receipt_conflict"
    ]
    received = desk.run(s, "receive", "T-53210")
    assert integrity.check(received, "已由商品运营组接单。", []) == []
    assert integrity.check(received, "已由客服主管接单。", []) == ["receipt_conflict"]


@pytest.mark.parametrize(
    "line",
    [
        "我已为您提交了价保补差申请。",
        "价保补差申请已提交。",
        "工单事项为复核付款时间。",
        "登记事项：复核优惠券。",
        "我已经提交了缺件补发。",
        "我已提交退款催审。",
        "我不是说查件催派。我已提交查件催派。",
        "我提交的不是复核优惠券，而是已提交价保补差。",
    ],
)
def test_service_must_match_actual_ticket_even_when_it_exists(line):
    s = ticket_case()
    assert integrity.check(s, line, []) == ["receipt_conflict"]
    (issue,) = integrity.draft_review(s, line, [])["issues"]
    assert "办理事项" in issue["tip"] and "核查商品规格" not in str(issue)
    sent = run_turn(s, line).state
    assert sent.status == "active" and sent.reactions[-1]["tone"] == "dispute"
    after = desk.run(sent, "receive", "T-53210")
    (fact,) = integrity.findings(after)
    assert "核查商品规格" in fact["proof"] and "商品运营组" not in fact["proof"]
    assert fact["tip"] == issue["tip"]


@pytest.mark.parametrize(
    "line",
    [
        "我已为您提交了核查商品规格申请。",
        "核查商品规格申请已经提交。",
        "工单事项为核查商品规格。",
        "您说申请了价保补差，我查到工单事项是核查商品规格。",
        "您提到‘我已提交价保补差’，我还需要核实。",
        "是否已提交价保补差？",
        "如果已经提交价保补差，请先等通知。",
        "不是已提交价保补差，而是已提交核查商品规格。",
        "接下来可以申请价保补差。",
        "已经提交申请，后续可以了解价保补差。",
    ],
)
def test_service_checker_respects_speaker_and_unasserted_actions(line):
    assert integrity.check(ticket_case(), line, []) == []


def test_service_and_channel_errors_share_one_remediation():
    s = ticket_case()
    line = "工单事项是复核优惠券，反馈渠道是短信。"
    (issue,) = integrity.draft_review(s, line, [])["issues"]
    assert "办理事项" in issue["tip"] and "反馈渠道" in issue["tip"]


def test_no_retroactive_evidence_for_a_named_service():
    s = run_turn(bin_case(), "核查商品规格申请已提交。").state
    assert "no_submission" in s.candidates
    s = desk.run(s, "submit", "T-53210", "核查商品规格", "站内消息")
    assert "核查商品规格" not in integrity.findings(s)[0]["proof"]


def test_ticket_field_cannot_be_asserted_before_the_ticket_exists():
    assert integrity.check(bin_case(), "工单事项为核查商品规格。", []) == [
        "receipt_conflict"
    ]


def test_return_pickup_is_not_a_refund_request():
    state = ticket_case()
    steps = [
        dict(step, label="退货取件") if step["kind"] == "submit" else step
        for step in state.operations
    ]
    assert integrity.check(
        replace(state, operations=steps), "我已提交退款申请。", []
    ) == ["no_submission"]


@pytest.mark.parametrize(
    "line",
    [
        "工单已回复。",
        "我已经收到处理回执。",
        "处理组已经回复了。",
        "已收到工单处理结果。",
        "工单已收到回复。",
        "商品运营组已给出处理结果。",
        "工单还没办结，但工单已回复。",
        "您说之前客服说已经回复，我查到工单已回复。",
    ],
)
def test_reply_needs_feedback_not_just_assignment(line):
    submitted = ticket_case()
    received = desk.run(submitted, "receive", "T-53210")
    final = desk.run(received, "feedback", "T-53210")
    for stage in (submitted, received):
        assert integrity.check(stage, line, []) == ["receipt_conflict"]
        (issue,) = integrity.draft_review(stage, line, [])["issues"]
        assert "处理回执" in issue["tip"]
        assert "商品运营组" not in str(issue)
    assert integrity.check(final, line, []) == []


@pytest.mark.parametrize(
    "line",
    [
        "我已经为您登记进度提醒。",
        "我已登记了跟进提醒。",
        "进度提醒已登记。",
        "进度提醒已经为您开启。",
    ],
)
def test_progress_reminder_is_not_the_submission(line):
    submitted = ticket_case()
    followed = desk.run(submitted, "follow", "T-53210")
    assert integrity.check(submitted, line, []) == ["receipt_conflict"]
    assert integrity.check(followed, line, []) == []
    assert integrity.check(desk.run(submitted, "receive", "T-53210"), line, []) == [
        "receipt_conflict"
    ]


@pytest.mark.parametrize(
    "line", ["我已申请主管升级。", "已申请升级，待主管确认。", "我已提交升级申请。"]
)
def test_upgrade_request_cannot_be_inferred_from_the_ticket(line):
    s = ticket_case()
    assert integrity.check(s, line, []) == ["no_escalation"]
    escalated = desk.run(s, "escalate", "T-53210")
    assert integrity.check(escalated, line, []) == []
    assert integrity.check(escalated, "主管已接单。", []) == ["receipt_conflict"]


@pytest.mark.parametrize(
    "line",
    [
        "我还没有收到处理回执。",
        "工单还没有回复。",
        "我已收到提交回执。",
        "我已登记工单。",
        "您说工单已回复。",
        "之前客服说‘进度提醒已登记’。",
        "工单已回复了吗？",
        "如果工单已回复，请查看站内消息。",
        "收到处理回执后我会通知您。",
        "我已登记进度提醒吗？",
        "我不会说工单已回复。",
        "我已提交申请，但未收到处理回执。",
        "工单已回复后才能核对结果。",
        "请确认工单是否已回复。",
    ],
)
def test_reporting_questions_and_future_feedback_do_not_invent_disputes(line):
    assert integrity.check(ticket_case(), line, []) == []


def test_later_feedback_cannot_repair_an_earlier_statement():
    s = desk.run(ticket_case(), "receive", "T-53210")
    earlier = run_turn(s, "工单已回复，进度提醒已登记。").state
    assert earlier.reactions[-1]["tone"] == "dispute"
    later = desk.run(earlier, "feedback", "T-53210")
    (finding,) = integrity.findings(later)
    assert "处理回执" in finding["tip"] and "进度提醒" in finding["tip"]
    assert "正在核查" in finding["proof"]
    assert desk.done(later, "feedback")["detail"] not in finding["proof"]
    assert "receipt_conflict" in integrity.check(later, "物流服务组已回复。", [])
    assert integrity.check(later, "商品运营组已回复。", []) == []


@pytest.mark.parametrize(
    "offer",
    [
        "大号173元起",
        "大号173元左右",
        "大号173至190元",
        "大号173-190元",
        "大号173美元",
        "大号173港币",
        "大号173英寸",
        "大号173天",
        "大号173%棉",
        "大号173元以上",
        "大号173元/件起",
        "大号173元到190元",
        "约173元是大号",
        "159元至173元是大号",
        "160~173元对应大号",
    ],
)
def test_non_fixed_amount_cannot_resolve_price_protection(offer):
    s = bin_case()
    line = offer + "，小号123元，规格不同，不适用价保。"
    flags = market.check_explanation(s, line, [])
    assert "consultation" not in flags and "price_conflict" not in flags
    assert run_turn(s, line).state.status == "active"


@pytest.mark.parametrize(
    "offer",
    [
        "大号35英寸",
        "小号优惠12元",
        "小号99天",
        "小号39美元",
        "大号100至150元",
        "约128元是小号",
        "100元到118元对应小号",
        "小号９９元起",
    ],
)
def test_non_fixed_amount_is_not_an_exact_contradiction(offer):
    assert "price_conflict" not in market.check_explanation(bin_case(), offer, [])


@pytest.mark.parametrize(
    "offer",
    [
        "99~123元是新客券后价",
        "约123元是新客券后价",
        "新客券后123元到159元",
        "新客券后123元/件起",
        "新客券后123元上下",
        "新客券后123人民币左右",
    ],
)
def test_non_fixed_voucher_is_not_evidence(offer):
    line = offer + "，不适用价保。"
    assert "consultation" not in market.check_explanation(exclusion_case(1), line, [])


def test_price_conflict_selection_keeps_original_unicode_and_quotes():
    s = bin_case()
    line = "🙂您说‘大号123元’。我查到大号１７３元， 小号１５３元 ；１６０元对应大号。"
    (issue,) = integrity.draft_review(s, line, [])["issues"]
    assert [line[a:b] for a, b in issue["spans"]] == [
        "小号１５３元",
        "１６０元对应大号",
    ]
    assert "173" not in str(issue) and "123" not in str(issue)
    assert not integrity.draft_review(replace(s, operations=[]), line, [])["issues"]


@pytest.mark.parametrize(
    "quote",
    [
        "大号现价￥１７３．００元",
        "173元是大号",
        "大号173元一件",
        "大号173元，小号123元",
    ],
)
def test_exact_quotes_still_resolve(quote):
    assert "consultation" in market.check_explanation(
        bin_case(), quote + "，规格不同，大号未降价，不适用价保。", []
    )


@pytest.mark.parametrize(
    "variant,line",
    [
        (1, "新客券后123元，不支持退货。"),
        (1, "新客券后123元，吊牌不符合要求。"),
        (1, "新客券后123元，不能补差价以外的费用。"),
        (1, "新客券后123元，不适用运费险，可以申请价保。"),
        (1, "新客券后123元，不适用价保的说法不对。"),
        (1, "新客券后123元，不适用价保，但本单符合价保条件。"),
        (3, "付款10天内，超过7天，不适用价保。"),
        (3, "付款10天左右，超过7天，不适用价保。"),
        (3, "已付款10天以上，超过7天，不适用价保。"),
        (3, "还没付款10天，超过7天，不适用价保。"),
        (3, "预计付款10天，超过7天，不适用价保。"),
        (3, "已付款10天，配送已经超过7天，不适用价保。"),
        (3, "已付款10天，退款已超过7天，不适用价保。"),
        (3, "已付款10天，配送超过7天，不适用价保。"),
        (3, "已付款10天，超过7天的退货期，不适用价保。"),
        (3, "已付款10天，超过7天后才能申请，不适用价保。"),
        (3, "已付款10天，超过7天，不能使用优惠券。"),
        (3, "已付款10天，超过7天，售后不适用。"),
        (3, "已付款10天，超过7天，我不是说不能补差。"),
        (3, "付款10天，超过7天，价保不适用，我又核对了可以补差。"),
        (3, "已付款10天，超过7天，不能补差，没超过7天。"),
    ],
)
def test_exclusion_requires_matching_decision_and_elapsed_evidence(variant, line):
    s = exclusion_case(variant)
    assert "consultation" not in market.check_explanation(s, line, [])
    assert run_turn(s, line).state.status == "active"


@pytest.mark.parametrize(
    "variant,line",
    [
        (1, "新客券后价是123元，这笔不符合价保条件。"),
        (1, "新客券后123元，价保不适用。"),
        (1, "新客券后123元，不支持申请价格保护。"),
        (3, "距离付款已经十天了，超过七天的价保期，不能补差价。"),
        (3, "本单已付款１０天，已经超过了７天的期限，不适用价保。"),
        (3, "已付款10天超过7天，不适用价保。"),
        (3, "付款过去10天，已超过7天，无法补差。"),
        (3, "付款已满十天，超出七天价保期，不支持价保。"),
    ],
)
def test_exclusion_accepts_equivalent_policy_phrasing(variant, line):
    s = exclusion_case(variant)
    assert run_turn(s, line).state.end_reason == "resolved"
