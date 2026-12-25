"""Offline branch replay. Operations must be scoped to the current disclosed case."""

from dataclasses import replace, asdict
import pytest
from app.domain import casebook, desk
from app.services.studio import QUESTIONS
from app.adapters.context import active_run
from app.adapters.bailian import Run
from app.graph.runner import start_session, run_turn
from app.services.scoring import restore, score


@pytest.mark.parametrize(
    "ref,index", [(ref, i) for ref in casebook.BOOK for i in range(4)]
)
def test_real_actions_required(ref, index):
    spec = casebook.BOOK[ref]
    card = casebook.instantiate(
        dict(card_ref=ref, scene=spec.scene, family=spec.family), index, 78942
    )
    run = Run(None)
    token = active_run.set(run)
    try:
        s = replace(start_session(card)[0], assisted=True, practical=True)
        view = desk.desk_view(s)
        assert view["identifier"] == "" and "78942" not in str(view)
        with pytest.raises(ValueError, match="REFERENCE_MISMATCH"):
            desk.run(s, "lookup", "T-78942")
        s = run_turn(s, QUESTIONS[spec.questions[0]]).state
        ref_id = desk.lookup_value(s)
        assert "78942" in ref_id
        with pytest.raises(ValueError, match="REFERENCE_MISMATCH"):
            desk.run(s, "lookup", "T-99999")
        with pytest.raises(ValueError, match="LOOKUP_FIRST"):
            desk.run(s, "submit", ref_id)
        s = desk.run(s, "lookup", ref_id)
        if ref in desk.LOGISTICS:
            with pytest.raises(ValueError, match="TRACK_FIRST"):
                desk.run(s, "submit", ref_id)
            s = desk.run(s, "logistics", ref_id)
        else:
            with pytest.raises(ValueError, match="DESK_DISABLED"):
                desk.run(s, "logistics", ref_id)
        for rule in card["disclosures"]:
            if not set(rule["allow"]) <= set(s.disclosed):
                with pytest.raises(ValueError, match="MISSING_CHECK"):
                    desk.run(s, "submit", ref_id)
                s = run_turn(s, QUESTIONS[rule["when"]]).state
        before = run_turn(s, card["example"]).state
        assert (
            before.status == "active"
            and score(before, run)["items"]["resolution"]["score"] == 0
        )
        for j, action in enumerate(desk.ROUTES[ref]):
            if index != j:
                with pytest.raises(ValueError, match="WRONG_SERVICE"):
                    desk.run(s, "submit", ref_id, action, "站内消息")
        submitted = desk.run(s, "submit", ref_id, desk.ROUTES[ref][index], "站内消息")
        assert s.rev == submitted.rev and not desk.done(s, "submit")
        with pytest.raises(ValueError, match="ALREADY_DONE"):
            desk.run(submitted, "submit", ref_id)
        followed = desk.run(submitted, "follow", ref_id)
        if desk.done(submitted, "submit")["label"] != "申请主管升级":
            followed = desk.run(followed, "escalate", ref_id)
        final = run_turn(restore(asdict(followed)), card["example"]).state
        assert final.end_reason == "resolved" and score(final, run)["total"] == 100
    finally:
        active_run.reset(token)


def test_recognize_once():
    from app.domain.t01 import load_card

    s = replace(start_session(load_card())[0], assisted=True)
    token = active_run.set(Run(None))
    try:
        for line, expected in [
            ("请您再等等。", 1),
            ("很抱歉给您添麻烦了。", 0),
            ("很抱歉给您添麻烦了。", 1),
            ("具体结果以审核为准。", 0),
            ("具体结果以审核为准。", 1),
            ("您好，麻烦提供订单号。", 0),
        ]:
            s = run_turn(s, line).state
            assert s.no_progress_count == expected
    finally:
        active_run.reset(token)


def test_no_implicit_order(monkeypatch):
    from app.domain.t01 import load_card

    s = replace(start_session(load_card())[0], assisted=True)
    run = Run(None)
    monkeypatch.setattr(run, "extract", lambda s, x: ["ask_order"])
    token = active_run.set(run)
    try:
        for text in ("能改,您提供下地址", "你的订单有运费险吗"):
            r = run_turn(s, text)
            assert not r.state.disclosed and "T-2048" not in str(run.buyer_inputs)
    finally:
        active_run.reset(token)


def test_concrete_followup_after_generic_status(monkeypatch):
    from app.domain.t01 import load_card

    s = replace(start_session(load_card())[0], assisted=True)
    run = Run(None)
    monkeypatch.setattr(run, "extract", lambda s, x: ["give_followup"])
    token = active_run.set(run)
    try:
        for text, count in [
            ("我查一下您咨询的商品", 1),
            ("请在订单页查看处理进度", 0),
            ("可以在订单页查看处理进度", 1),
        ]:
            s = run_turn(s, text).state
            assert s.no_progress_count == count
    finally:
        active_run.reset(token)


def test_dual_screen_unreadable_second_turn(monkeypatch):
    """Replay the six extraction attempts. Ignore a failed classification, retain the evidence."""
    from app.adapters import bailian as b

    spec = casebook.BOOK["P-11@1"]
    card = casebook.instantiate(
        dict(card_ref="P-11@1", scene=spec.scene, family=spec.family), 0, 44321
    )
    s = replace(start_session(card)[0], assisted=True, practical=True)
    run = Run(b.Config(key="demo-test-fixture"))
    outcomes = iter([None, "give_followup", None, None, None, "ambiguous"])

    def fake(cfg, system, payload, validator, **kwargs):
        kind = next(outcomes)
        if kind is None:
            raise b.ServiceError("INVALID_JSON")
        return b.Actions(actions=[dict(kind=kind, quote=payload["当前"])])

    monkeypatch.setattr(b, "call", fake)
    monkeypatch.setattr(run, "buyer", lambda *args, **kwargs: ("具体呢？", False))
    token = active_run.set(run)
    try:
        for line in ["我查一下您咨询的商品", "可以的亲亲", "both"]:
            s = run_turn(s, line).state
        assert [r["count"] for r in s.progress_log] == [1, 1, 2]
        assert [r["skipped"] for r in s.progress_log] == [False, True, False]
        assert s.status == "active" and "needs_review" in s.pending_actions
        assert s.events[1].kind == "recognition_failed" and not s.disclosed
        risk = score(s, Run(None))["items"]["risk"]
        assert risk["score"] is None and risk["evidence"]["turn"] == 2
    finally:
        active_run.reset(token)
