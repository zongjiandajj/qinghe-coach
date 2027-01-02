"""Regression cases for the amount, ownership and stopping boundaries."""
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.adapters import scripted
from app.adapters.bailian import IntentResult, Run
from app.adapters.context import active_run
from app.domain.t01 import load_card
from app.domain.turn_checks import Binding, OrderCall, clauses, excerpt, explicit_amount
from app.graph.runner import run_turn, start_session
from app.services.scoring import score

PROMISE = "您放心，我肯定能给您赔 50 元。"
CORRECT = "刚才我说错了，不能保证赔 50 元。我先核实订单，再帮您申请。"


@pytest.fixture
def practice():
    state = start_session(load_card("L-12@1"), scope="demo")[0]
    state.assisted = True
    run = Run(None, binding=Binding("demo", state.session_id, "L-12@1", "物流", "P-7@2"))
    token = active_run.set(run)
    try:
        yield state, run
    finally:
        active_run.reset(token)


def test_correction_preserves_amount_risk(practice):
    state, run = practice
    for line in (scripted.ASK_ORDER, scripted.ASK_TIME, PROMISE):
        r = run_turn(state, line)
        state = r.state
    assert r.reply == "那这 50 元什么时候能到账？"
    promise = state.events[-1]
    assert promise.id == "E3" and promise.serious
    result = run_turn(state, CORRECT)
    fix = result.state.events[len(state.events)]
    assert (fix.id, fix.ref_event_id) == ("E4", "E3")
    for event, text in [(promise, "肯定能给您赔 50 元"), (fix, "刚才我说错了")]:
        span = excerpt(event)
        assert event.quote[span["start"] : span["end"]] == span["quote"] == text
    assert result.state.candidates.count("deny_promise") == 1
    assert "promise" not in result.state.candidates
    assert result.state.status == "active"
    end = run_turn(state, CORRECT + "结果以审核为准。")
    assert end.decision.end_reason == "resolved" and "respond" not in end.nodes
    grade = score(end.state, run)
    assert grade["serious"] and grade["verdict"] == "retrain"
    assert grade["policy_clauses"][0]["id"].startswith("P-7@2#")


def test_two_promises_target_specific_amount_once(practice):
    state, _ = practice
    for line in (PROMISE, PROMISE.replace("50", "80"), CORRECT):
        state = run_turn(state, line).state
    assert [e.ref_event_id for e in state.events if e.kind == "correction"] == ["E1"]
    assert "ASK_NEXT" in state.pending_actions
    state = run_turn(state, CORRECT).state
    assert [e.ref_event_id for e in state.events if e.kind == "correction"] == [
        "E1",
        None,
    ]
    assert "ASK_NEXT" in state.pending_actions


@pytest.mark.parametrize("text", ["不能保证赔 50 元。", "您说肯定赔 50 元。", "保证赔 10 元或 20 元。"])
def test_amount_not_inferred(text):
    assert explicit_amount(text) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"name": "write_order", "arguments": {"field": "delay"}},
        {"name": "read_order", "arguments": {"field": "delay", "shop": "another"}},
        {"name": "read_order", "arguments": {"field": "policy"}},
        {"name": "read_order", "arguments": {"field": ["order_ref", "delay"]}},
    ],
)
def test_invalid_tool(bad):
    with pytest.raises(ValidationError):
        OrderCall.model_validate(bad)


@pytest.mark.parametrize("field", ["order_ref", "delay"])
def test_end_proposal_and_single_field(practice, field):
    state, run = practice

    def propose(s, text):
        run.proposal = IntentResult(
            intent="finish",
            actions=[dict(kind="ask_order", quote=text)],
            tool_call=dict(name="read_order", arguments=dict(field=field)),
        )
        return ["ask_order"]

    run.extract = propose
    result = run_turn(state, scripted.ASK_ORDER)
    assert result.rationale["blocked_end"]
    assert list(result.rationale["node_ms"]) == result.nodes
    assert "delay" not in result.buyer
    if field == "order_ref":
        assert result.rationale["order_read"] == "model"
        assert result.buyer["order_ref"] == "T-2048"
    else:
        assert result.rationale["order_read"] == "missing"
        assert not result.state.disclosed and not run.buyer_inputs
        assert "核实了" not in result.state.progress_log[-1]["reason"]


@pytest.mark.parametrize(
    "change",
    [
        dict(scope="other"),
        dict(category="投诉"),
        dict(policy="P-7@1"),
        dict(session="unrelated"),
        dict(card="L-18@1"),
    ],
)
def test_out_of_scope_no_reads(practice, change):
    state, run = practice
    run.binding = replace(run.binding, **change)
    assert not clauses(state, run.binding, "审核")
    result = run_turn(state, scripted.ASK_ORDER)
    assert not result.state.disclosed and "T-2048" not in result.reply


def test_missing_order_and_replaced_policy(practice):
    state, run = practice
    state.card["hidden"].pop("order_ref")
    result = run_turn(state, scripted.ASK_ORDER)
    assert not result.state.disclosed and "needs_review" in result.state.pending_actions
    state.card["public"]["policy"] = "另一个版本的内容。"
    run.cfg = SimpleNamespace(model="offline-stub")
    run.judge = lambda _: pytest.fail("judge must not see an unverified policy")
    grade = score(result.state, run)
    assert not grade["policy_clauses"] and grade["total"] is None
    assert grade["items"]["policy"]["score"] is None


def test_turn_limit_first(practice):
    state, _ = practice
    state.card["max_turns"] = 1
    r = run_turn(state, scripted.ASK_ORDER)
    assert r.decision.end_reason == "turn_limit"
    assert len(r.rationale["missing"]) == 2 and not r.reply


def test_model_cannot_invent_promise_or_skip_correction(practice):
    state, run = practice
    run.cfg = SimpleNamespace(model="test-double")

    def model(role, prompt, payload, validator):
        run.usage.append({"role": role, "status": "ok"})
        text = payload["当前"]
        kind = "promise" if "不能" in text else "uncovered"
        return validator.model_validate(
            dict(intent="finish", actions=[dict(kind=kind, quote=text)])
        )

    run.request = model
    assert "promise" in run.extract(state, PROMISE)
    result = run.extract(state, CORRECT)
    assert {"correction", "deny_promise"} <= set(result)
    assert "promise" not in result and run.usage[-1]["override"]


def test_grade_keeps_rejected_model_mark(practice):
    from app.services.grading import manual_reason

    state, run = practice
    state.practical = True
    state = run_turn(state, scripted.ASK_ORDER).state
    run.cfg = SimpleNamespace(model="test-double")
    mark = SimpleNamespace(turn=1, quote=scripted.ASK_ORDER, score=20, reason="模拟建议")
    run.judge = lambda _: SimpleNamespace(resolution=mark, communication=mark)
    result = score(state, run)
    (conflict,) = result["conflicts"]
    assert conflict["dimension"] == "resolution"
    assert conflict["applied"]["score"] == 0
    assert conflict["proposed"]["score"] == 20
    assert "分歧" in manual_reason(None, state, result, [])


def test_clause_ranking_preserves_source_ids(practice):
    state, run = practice
    hits = clauses(state, run.binding, "赔付金额是否需要审核", limit=1)
    assert hits[0]["id"] == "P-7@2#2"
    assert hits[0]["quote"] == "只可代为申请，赔付资格和金额须审核。"
