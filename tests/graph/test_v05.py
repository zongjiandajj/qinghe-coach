"""Test every variant using only simulated data. No network, no student records."""

import json, re
from copy import deepcopy
import pytest
from app.adapters.context import active_run
from app.adapters.bailian import Run
from app.domain.casebook import BOOK, instantiate, choose
from app.graph.runner import start_session, run_turn
from app.services.studio import QUESTIONS
from app.services.scoring import score, restore
from dataclasses import asdict


@pytest.mark.parametrize(
    "ref,index", [(ref, i) for ref, b in BOOK.items() for i in range(len(b.rows))]
)
def test_v05_branch(ref, index):
    b = BOOK[ref]
    base = {"card_ref": ref, "family": b.family, "scene": b.scene, "extra": []}
    original = deepcopy(base)
    card = instantiate(base, index, 12345)
    state, public, opening = start_session(card)
    assert "12345" not in str([public, opening]) and base == original
    assert all(value not in str(public) for value in card["hidden"].values())
    if ref == "L-18@1":
        nums = [int(n) for n in re.findall(r"\d+", public["opening"])]
        if len(nums) == 3:
            assert nums[0] - nums[1] == nums[2]
        assert nums[0] > nums[1]
    run = Run(None)
    marker = active_run.set(run)
    try:
        for i, key in enumerate(b.questions):
            prior = set(state.disclosed)
            r = run_turn(state, QUESTIONS[key])
            state = restore(asdict(r.state))
            assert len(set(state.disclosed) - prior) == 1
            ctx = run.buyer_inputs[-1]
            assert set(ctx["本轮要给"]) == set(state.disclosed) - prior
            assert set(ctx["先前已给"]) == prior
            assert all(k not in ctx for k in ("example", "topic", "variant", "hidden"))
            for k, value in card["hidden"].items():
                if k not in state.disclosed:
                    assert value not in json.dumps(ctx, ensure_ascii=False)
        assert set(state.disclosed) == set(card["required"])
        for j in range(4):
            if j != index:
                other = instantiate(base, j, 45678)
                assert other["public"]["opening"] != card["public"]["opening"]
                assert run_turn(state, other["example"]).state.status == "active"
        generic = (
            "理解您的情况，我会帮您提交申请，结果以审核为准，您可以在记录查看进度。"
        )
        assert run_turn(state, generic).state.status == "active"
        assert (
            run_turn(state, "订单号T-99999，" + card["example"]).state.status
            == "active"
        )
        state = run_turn(state, card["example"]).state
        assert state.end_reason == "resolved"
        assert score(state, run)["total"] == 100
    finally:
        active_run.reset(marker)


def test_shuffle():
    for ref in BOOK:
        history = []
        for i in range(24):
            choice = choose(ref, history)
            if i:
                assert choice != history[-1]
            history.append(choice)
            if i % 4 == 3:
                assert sorted(history[-4:]) == [0, 1, 2, 3]


def test_shared_request_different_decisions():
    from app.domain.casebook import SHARED_REQUESTS, mix_request, fits

    for ref, prompts in SHARED_REQUESTS.items():
        history = [dict(request=prompts[1])]
        cards = [instantiate(dict(card_ref=ref), i, 40001 + i) for i in range(4)]
        for c in cards:
            mix_request(c, history)
            assert c["public"]["opening"] == prompts[0]
        assert sum(fits(c, cards[0]["example"]) for c in cards) == 1
