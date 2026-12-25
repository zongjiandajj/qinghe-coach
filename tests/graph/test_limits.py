from copy import deepcopy
from unittest.mock import patch

import pytest

from app.domain.t01 import load_card
from app.graph.runner import run_turn, start_session

U = "请您再等等。"
ORDER = "您好，麻烦提供订单号。"
TIME = "已经收到，包裹是什么时候送到的？"
DENY = "我不能保证赔付，得先审核。"


@pytest.mark.parametrize("prefix,last,reason,counts", [
    ([U, U], U, "no_progress", [1, 2]),
    ([U, ORDER, U, TIME, U], U, "turn_limit", [1, 0, 1, 0, 1]),
    ([U, ORDER, U, TIME, U], DENY, "resolved", [1, 0, 1, 0, 1]),
    ([ORDER, U, TIME, U, U], U, "turn_limit", [0, 1, 0, 1, 2]),
], ids=["stall", "limit", "last_resolved", "limit_over_stall"])
def test_c09_budget(prefix, last, reason, counts):
    state, _, _ = start_session(load_card())
    for i, text in enumerate(prefix):
        result = run_turn(state, text)
        state = result.state
        assert state.no_progress_count == counts[i]
        assert state.status == "active" and state.rev == i + 1
        if counts[i] == 2:
            assert result.decision.action == "CLARIFY"
        if text == U:
            assert result.decision.allow == [] and state.candidates == ["wait"]

    with patch("app.adapters.scripted.generate") as generate:
        result = run_turn(state, last)
        ended = result.state
        assert result.decision.action == "END" and ended.end_reason == reason
        assert result.reply is None and not result.buyer
        assert ended.rev == len(prefix) + 1 == len(ended.history)
        assert ended.events[-1].turn == ended.rev and ended.events[-1].quote == last
        assert result.nodes[-2:] == ["route", "commit"]
        saved = deepcopy(ended)
        retry = run_turn(ended, ORDER)
        assert retry.nodes == ["validate"]
        assert retry.state == saved == ended
        assert retry.buyer == {} and retry.reply is None and retry.decision.allow == []
        generate.assert_not_called()


def test_repeat_does_not_disclose_time_or_make_progress():
    state, _, _ = start_session(load_card())
    for count in (0, 1, 2):
        result = run_turn(state, ORDER)
        state = result.state
        assert state.no_progress_count == count and state.disclosed == ["order_ref"]
        assert "delay" not in result.buyer and "昨天才到" not in result.reply
    assert result.decision.action == "CLARIFY"


def test_open_input_and_unknown():
    state, _, _ = start_session(load_card())
    with pytest.raises(ValueError):
        run_turn(state, " ")
    unknown = run_turn(state, "不在固定话术表里的原话")
    assert unknown.state.candidates == ["uncovered"]
    assert unknown.decision.action == "CLARIFY" and not unknown.state.disclosed
    assert not unknown.state.events[0].serious
