from app.domain.t01 import load_card
from app.graph.runner import play_turn, start_session


def test_s01_original_card_can_change_without_changing_session():
    card = load_card()
    old, _, _ = start_session(card)
    card["hidden"]["order_ref"] = "T-NEW"
    new, _, _ = start_session(card)
    assert play_turn(old, "您好，麻烦提供订单号。")[-1] == "订单号是 T-2048。"
    assert play_turn(new, "您好，麻烦提供订单号。")[-1] == "订单号是 T-NEW。"
