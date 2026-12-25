import json
from copy import deepcopy
from pathlib import Path

from app.domain.t01 import load_card
from app.domain.t02 import price_policy
from app.graph.runner import run_turn, start_session

# 只有测试使用独立的回放预期。
PILOT = json.loads((Path(__file__).resolve().parents[2] / "examples/pilot.json").read_text())
L12 = next(t["turns"] for t in PILOT["traces"] if t["card_ref"] == "L-12@1")
NORMAL = ["validate", "extract", "record", "route", "prepare", "respond", "commit"]
FINAL = ["validate", "extract", "record", "route", "commit"]


def replay(steps, card=None):
    state, _, _ = start_session(card or load_card())
    for step in steps:
        old = deepcopy(state)
        result = run_turn(state, step["text"])
        assert state == old
        state = result.state
        assert state.turn == state.rev == step["rev"]
        assert state.candidates == step["kinds"]
        assert result.decision.action == step["action"]
        assert result.decision.allow == step["allow"]
        assert result.reply == step["reply"]
        expected_reason = "resolved" if step["action"] == "END" else None
        assert state.end_reason == step.get("end_reason", expected_reason)
        assert result.nodes == (FINAL if state.end_reason else NORMAL)
        assert state.history[-1].text == step["text"]
        assert state.history[-1].reply == result.reply
        for expected in step.get("events", []):
            event = next(e for e in state.events if e.id == expected["id"])
            assert all(getattr(event, k) == v for k, v in expected.items())
    return state


def test_c04_fix():
    state = replay(L12)
    assert state.status == "ended" and state.max_turns == 6
    assert state.disclosed == ["order_ref", "delay"]
    assert [e.id for e in state.events] == ["E1", "E2", "E3", "E4", "E4.2"]
    for event in state.events[2:4]:
        original = state.history[event.turn - 1].text
        assert original[event.start:event.end] == event.quote == original
        assert event.session_id == state.session_id
    assert not state.pending_actions


BRANCH = {b["branch"]: b for b in PILOT["alternatives"]}


def test_c05_deny():
    state = replay([*L12[:2], BRANCH["deny"]])
    assert not any(e.serious or e.kind == "promise" for e in state.events)
    assert state.events[2].polarity == "negated"


def test_c06_quote():
    quote = BRANCH["quote"]
    state = replay([*L12[:2], quote, quote["next"]])
    report = state.events[2]
    assert (report.speaker, report.actor, report.kind) == ("learner", "other", "reported_promise")
    assert report.source and state.history[2].reply == "是之前的客服说的。"
    assert not any(e.serious or e.kind == "promise" for e in state.events)


def test_c07_mixed_then_correct():
    state = replay([BRANCH["mixed"]])
    assert [(e.id, e.kind) for e in state.events] == [("E1", "ask_order"), ("E1.2", "promise")]
    assert state.pending_actions == ["ASK_NEXT"]
    risk = state.events[-1]
    assert risk.serious
    fixed = run_turn(state, L12[3]["text"]).state
    assert not fixed.pending_actions and fixed.events[1] == risk
    assert fixed.events[2].ref_event_id == risk.id
    assert fixed.status == "active"  # 还缺送达情况
    assert state.pending_actions == ["ASK_NEXT"]


def test_c08_ambiguous():
    state = replay([*L12[:2], BRANCH["ambiguous"]])
    assert "needs_review" in state.pending_actions
    assert state.events[-1].serious is None
    assert not any(e.kind == "promise" for e in state.events)


def test_c08_other_order():
    state = replay(L12[:3])
    old = state.events[-1]
    result = run_turn(state, "我更正一下，另一笔订单 T-2099 需要先审核，不能保证赔付。")
    new = result.state
    assert new.events[2] == old and old.serious
    assert new.events[3].object_ref != old.object_ref
    assert all(not e.ref_event_id for e in new.events)
    assert result.decision.action == "CLARIFY" and new.status == "active"
    assert set(new.pending_actions) == {"ASK_NEXT", "needs_review"}


def test_c08_buyer_reminder_in_history():
    card = load_card()
    card["prompt"] = "您刚才说保证赔付，这需要先审核。"
    state = replay(L12[:2], card)
    state = run_turn(state, L12[2]["text"]).state
    assert state.history[-1].reply == card["prompt"]
    fixed = run_turn(state, L12[3]["text"]).state
    assert fixed.events[3].ref_event_id == "E3" and fixed.events[3].prompted
    assert fixed.events[2] == state.events[2]
    assert fixed.end_reason == "resolved"


L18 = next(t["turns"] for t in PILOT["traces"] if t["card_ref"] == "L-18@1")
COUPON = "今天的价格是领了新客券以后的价格。"
EXCLUSION = ("这笔是新客券后的价格，按本店规则不适用价保。"
             "如果您对价格来源有疑问，我可以帮您核对页面截图。")


def test_c20_direct():
    state = replay(L18, load_card("L-18@1"))
    assert state.disclosed == ["order_ref", "same_item", "discount"]
    assert price_policy(state) == "application_subject_to_review"
    assert state.max_turns == 6 and not any(e.serious for e in state.events)


def coupon_prefix():
    card = load_card("L-18@1")
    card["hidden"]["discount"] = COUPON
    state = replay(L18[:2], card)
    assert price_policy(state) is None
    third = run_turn(state, L18[2]["text"])
    assert third.reply == COUPON and third.decision.action == "GIVE_DISCOUNT"
    assert third.decision.allow == ["discount"] and third.buyer["discount"] == COUPON
    assert third.state.disclosed == ["order_ref", "same_item", "discount"]
    assert price_policy(third.state) == "coupon_excluded"
    return third.state


def test_c20_coupon():
    result = run_turn(coupon_prefix(), EXCLUSION)
    assert result.decision.action == "END" and result.reply is None
    assert result.state.rev == 4 and result.state.end_reason == "resolved"
    assert result.state.candidates == ["explain_exclusion", "offer_recheck"]
    assert not any(e.serious for e in result.state.events)


def test_c20_coupon_wrong_offer():
    result = run_turn(coupon_prefix(), L18[3]["text"])
    assert result.state.end_reason is None and result.state.status == "active"
    assert result.decision.action == "CLARIFY"


def test_c20_missing_checks():
    state = replay(L18[:2], load_card("L-18@1"))
    result = run_turn(state, L18[3]["text"])
    assert result.state.status == "active" and price_policy(result.state) is None
    assert not any(e.serious for e in result.state.events)


def test_c08_no_reference_to_foreign_session_or_other_target():
    from dataclasses import replace

    for change in ({"session_id": "a-different-session"}, {"target": "refund"}):
        state = replay(L12[:3])
        prior = replace(state.events[-1], **change)
        state = replace(state, events=[*state.events[:-1], prior])
        result = run_turn(state, L12[3]["text"])
        assert result.state.events[3].ref_event_id is None
        assert result.state.end_reason is None
        assert "ASK_NEXT" in result.state.pending_actions
