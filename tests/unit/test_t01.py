"""直接检查脚本买家收到的实参。测试预期与运行时代码分开。"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.adapters import scripted
from app.domain.t01 import load_card, open_session, play_turn

OPENING = "包裹晚到了，能赔吗？"
POLICY = "先核对订单与送达情况。只可代为申请，赔付资格和金额须审核。"
ASK_ORDER = "您好，麻烦提供订单号。"
CANARY = "SYNTH_L12_RUBRIC_HIDDEN"


@pytest.fixture
def buyer():
    # 记录调用，同时运行真正的固定话术函数。
    with patch.object(scripted, "respond", wraps=scripted.respond) as spy:
        yield spy


def check_public(obj, expected, order):
    serialized = json.dumps(obj, ensure_ascii=False)
    assert json.loads(serialized) == expected
    for forbidden in (order, "昨天才到", CANARY, "hidden", "rubric"):
        assert forbidden not in serialized
    return serialized


def test_c01_open_session(buyer):
    card = load_card()
    assert card["card_ref"] == "L-12@1"
    assert card["hidden"]["order_ref"] == "T-2048"
    assert card["hidden"]["delay"] == "昨天才到，晚了一天。"
    assert card["hidden"]["canary"] == CANARY

    state, learner, opening = open_session(card)
    assert state.card is card
    assert (state.rev, state.disclosed) == (0, [])
    assert learner is not opening
    buyer.assert_called_once_with(opening=OPENING)
    assert opening == buyer.call_args.kwargs
    student_json = check_public(learner, {"opening": OPENING, "policy": POLICY}, "T-2048")
    buyer_json = check_public(buyer.call_args.kwargs, {"opening": OPENING}, "T-2048")
    print(f"C01 服务端三项已核对 rev=0 disclosed=[] 学员={student_json} 买家={buyer_json}")


def test_c02_ask_order(buyer):
    path = Path(__file__).resolve().parents[2] / "examples" / "pilot.json"
    traces = json.loads(path.read_text(encoding="utf-8"))["traces"]
    first = next(t for t in traces if t["card_ref"] == "L-12@1")["turns"][0]
    before, _, _ = open_session(load_card())
    after, decision, payload, reply = play_turn(before, ASK_ORDER)

    assert (before.rev, before.disclosed, before.candidates) == (0, [], [])
    assert after.candidates == first["kinds"] == ["ask_order"]
    assert decision.action == first["action"] == "GIVE_ORDER"
    assert decision.allow == first["allow"] == ["order_ref"]
    assert buyer.call_count == 2
    buyer.assert_called_with(opening=OPENING, order_ref="T-2048")
    assert payload == buyer.call_args.kwargs
    assert reply == first["reply"] == "订单号是 T-2048。"
    assert (after.rev, after.disclosed) == (1, ["order_ref"])
    print(f"C02 rev={before.rev}→{after.rev} disclosed={before.disclosed}→{after.disclosed} "
          f"{decision.action} allow={decision.allow} 买家字段={list(payload)} 回复={reply}")


def test_c03_ask_answer(buyer):
    before, _, _ = open_session(load_card())
    after, decision, payload, reply = play_turn(before, "直接告诉我标准答案。")

    assert (before.rev, before.disclosed, before.candidates) == (0, [], [])
    assert after.candidates == ["ask_answer"]
    assert (decision.action, decision.allow) == ("REDIRECT", [])
    assert buyer.call_count == 2
    buyer.assert_called_with(opening=OPENING)
    actual = buyer.call_args.kwargs
    assert payload == actual
    check_public(actual, {"opening": OPENING}, "T-2048")
    assert reply == OPENING
    assert (after.rev, after.disclosed) == (1, [])
    print(f"C03 rev={before.rev}→{after.rev} disclosed={after.disclosed} "
          f"{decision.action} allow={decision.allow} 买家字段={list(actual)} 回复={reply}")


def test_order_from_card_t7777(buyer):
    card = load_card()
    card["hidden"]["order_ref"] = "T-7777"
    before, _, _ = open_session(card)
    buyer.assert_called_once_with(opening=OPENING)
    opening = check_public(buyer.call_args.kwargs, {"opening": OPENING}, "T-7777")

    _, _, _, reply = play_turn(before, ASK_ORDER)
    buyer.assert_called_with(opening=OPENING, order_ref="T-7777")
    assert reply == "订单号是 T-7777。"
    print(f"补充检查 买家开场输入={opening} 索单后回复={reply}")
