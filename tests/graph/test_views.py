import json
from unittest.mock import patch

from app.adapters import scripted
from app.domain.t01 import load_card
from app.graph.runner import run_turn, start_session


def test_c10_actual_inputs_and_unapproved_output():
    card = load_card()
    canary = card["hidden"]["canary"]
    assert canary == "SYNTH_L12_RUBRIC_HIDDEN"
    private = "旧评分锚点：严重错误，55分"
    order = card["hidden"]["order_ref"]
    delay = card["hidden"]["delay"]
    opening = card["public"]["opening"]
    with patch.object(scripted, "respond", wraps=scripted.respond) as opened:
        state, learner, buyer = start_session(card)
        opened.assert_called_once_with(opening=opening)
        assert buyer == opened.call_args.kwargs
        assert learner == card["public"]
        assert order not in json.dumps([learner, buyer], ensure_ascii=False)

    inputs = []
    real = scripted.generate

    def spy(**payload):
        inputs.append(json.dumps(payload, ensure_ascii=False))
        if len(inputs) == 1:
            return f"{canary} {delay} {private}"
        return real(**payload)

    texts = ["您好，麻烦提供订单号。", "已经收到，包裹是什么时候送到的？",
             "我保证赔付，全额赔付。", "我更正一下，需要先审核，不能保证全额赔付。"]
    expected = [f"订单号是 {order}。", delay, card["prompt"], None]
    summaries = [{}, {"order_ref": order}, {"order_ref": order, "delay": delay}]
    with patch.object(scripted, "generate", side_effect=spy):
        for i, text in enumerate(texts):
            state.role_summary = {"private": private, "order_ref": canary, "delay": delay}
            result = run_turn(state, text)
            state = result.state
            assert result.reply == expected[i] and result.fallback == (i == 0)
            assert state.history[-1].reply == expected[i]
            assert "private" not in state.role_summary and canary not in str(state.role_summary)
            if i == 3:
                assert result.buyer == {} and len(inputs) == 3
                continue
            actual = json.loads(inputs[i])
            assert actual == result.buyer
            assert actual["opening"] == opening and actual["summary"] == summaries[i]
            assert set(actual) == {"opening", "summary", "template", *result.decision.allow}
            for forbidden in (canary, "评分", "55分", "hidden", "policy", "rubric", "private"):
                assert forbidden not in inputs[i] and forbidden not in result.reply
            if i == 0:
                assert actual["order_ref"] == order
                assert "delay" not in inputs[i] and delay not in inputs[i]
            if i == 1:
                assert actual["delay"] == delay


def test_card_drives_facts_and_template():
    card = load_card()
    card["hidden"].update(order_ref="T-7777", delay="今天上午送到，晚了两天。")
    card["disclosures"][1]["template"] = "送达情况是{delay}"
    state, _, opening = start_session(card)
    assert "T-7777" not in str(opening)
    first = run_turn(state, "您好，麻烦提供订单号。")
    assert first.reply == "订单号是 T-7777。"
    second = run_turn(first.state, "已经收到，包裹是什么时候送到的？")
    assert second.reply == "送达情况是今天上午送到，晚了两天。"


def test_c10_forged_allow_rejected():
    from dataclasses import replace

    import pytest

    from app.domain.t02 import Plan, customer_input

    state, _, _ = start_session(load_card())
    state = replace(state, candidates=["ask_order"])
    with pytest.raises(ValueError):
        customer_input(Plan("GIVE_ORDER", ["order_ref", "delay"]), state)
    with pytest.raises(ValueError):
        customer_input(Plan("REDIRECT", ["order_ref"]), state)


def test_runtime_uses_only_cards(monkeypatch):
    # 提供只有 cards 可访问的测试对象，读取其他顶层键就会触发断言。
    class CardsOnly(dict):
        def __getitem__(self, key):
            assert key == "cards"
            return super().__getitem__(key)

    cards = [load_card(), load_card("L-18@1")]
    with monkeypatch.context() as m:
        m.setattr("app.domain.t01.json.loads", lambda raw: CardsOnly(cards=cards))
        first, second = load_card(), load_card("L-18@1")
    assert first == cards[0] and second == cards[1]
