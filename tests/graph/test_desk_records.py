"""Visibility, source separation and compatibility for the simulated workbench."""

from dataclasses import asdict, replace

import pytest

from app.domain import casebook, desk
from app.domain.t02 import Session
from app.services.scoring import restore


def scenario(ref, i):
    spec = casebook.BOOK[ref]
    card = casebook.instantiate(
        dict(card_ref=ref, scene=spec.scene, family=spec.family), i, 68145
    )
    return Session(card=card, practical=True)


@pytest.mark.parametrize("ref,i", [(ref, i) for ref in casebook.BOOK for i in range(4)])
def test_project_only_after_authorized_lookup(ref, i):
    s = scenario(ref, i)
    assert desk.desk_view(s)["record"] is None
    s = replace(s, disclosed=s.card["required"][:1])
    identifier = desk.lookup_value(s)
    assert desk.desk_view(s)["record"] is None
    with pytest.raises(ValueError, match="REFERENCE_MISMATCH"):
        desk.run(s, "lookup", "T-00000")
    s = desk.run(s, "lookup", identifier)
    result = desk.desk_view(s)
    assert not result["receipt"]
    rows = result["record"]["fields"]
    assert len(rows) >= 2 and identifier in rows.values()
    assert not result["record"]["buyer"]
    assert "已匹配本场记录" not in str(result)
    for k, v in s.card["hidden"].items():
        if k not in s.disclosed:
            assert v not in str(result)
    if ref in desk.LOGISTICS:
        assert rows["物流记录"] == "待查询"
        s = desk.run(s, "logistics", identifier)
        assert desk.desk_view(s)["record"]["fields"]["物流记录"] == "见下方轨迹"
    s = replace(s, disclosed=list(s.card["required"]))
    s = desk.run(s, "submit", identifier, desk.ROUTES[ref][i], "站内消息")
    after = desk.desk_view(s)
    assert after["receipt"]["反馈渠道"] == "站内消息"
    assert "尚无回执" in after["receipt"]["处理结果"]
    assert after == desk.desk_view(restore(asdict(s)))


def test_legacy_receipt_and_buyer_price_are_not_a_store_quote():
    s = scenario("L-18@1", 2)
    s.card.pop("shop_prices", None)  # Legacy snapshot predates structured quotes.
    s.card["public"]["opening"] = (
        "上周买的收纳箱 173 元，现在标 123 元，退了重拍划算吗？"
    )
    lookup = {
        "kind": "lookup",
        "turn": 1,
        "label": "查询订单",
        "detail": "T-68145 · 营销 · 已匹配本场记录",
    }
    s = replace(s, disclosed=["order_ref"], operations=[lookup])
    record = desk.desk_view(s)["record"]
    assert record["fields"]["实付金额"] == "¥173"
    assert record["fields"]["商品"] == "收纳箱 · 大号"
    assert "小号" not in str(record) and "¥123" not in str(record)
    s = replace(s, disclosed=["order_ref", "same_item"])
    record = desk.desk_view(s)["record"]
    assert record["buyer"]["页面报价"] == "小号 · ¥123"
    assert record["fields"]["大号现价"] == "¥173 · 模拟商品库"
    assert "优惠来源" not in record["buyer"]
    s = replace(s, disclosed=s.disclosed + ["discount"])
    s = desk.run(s, "submit", "T-68145", "核查商品规格", "站内消息")
    s = desk.run(s, "follow", "T-68145")
    s = desk.run(s, "escalate", "T-68145")
    snapshot = asdict(s)
    view = desk.desk_view(s)
    assert view["receipt"]["当前进度"] == "已申请升级，待主管确认"
    assert view["receipt"]["进度提醒"] == "已登记进度提醒"
    assert "不用券" in view["record"]["buyer"]["优惠来源"]
    assert snapshot == asdict(s) and s.operations[0] == lookup


@pytest.mark.parametrize("ref,i", [(key, i) for key in casebook.BOOK for i in range(4)])
def test_dispatch_lifecycle(ref, i):
    s = scenario(ref, i)
    s = replace(s, disclosed=list(s.card["required"]))
    number = desk.lookup_value(s)
    s = desk.run(s, "lookup", number)
    if ref in desk.LOGISTICS:
        s = desk.run(s, "logistics", number)
    with pytest.raises(ValueError, match="SUBMIT_FIRST"):
        desk.run(s, "receive", number)
    s = desk.run(s, "submit", number, desk.ROUTES[ref][i], "站内消息")
    with pytest.raises(ValueError, match="RECEIVE_FIRST"):
        desk.run(s, "feedback", number)
    if i == 2:
        s = desk.run(s, "escalate", number)
    s = replace(s, no_progress_count=2)
    accepted = desk.run(s, "receive", number)
    assert accepted.rev == s.rev and accepted.no_progress_count == 2
    if i == 2:
        assert desk.desk_view(accepted)["receipt"]["处理人"] == "客服主管"
    with pytest.raises(ValueError, match="TICKET_ADVANCED"):
        desk.run(accepted, "escalate" if i != 2 else "follow", number)
    final = desk.run(accepted, "feedback", number)
    view = desk.desk_view(final)
    assert view["receipt"]["处理结果"] == view["timeline"][-1]["text"]
    assert [r["minute"] for r in view["timeline"][-2:]] == [5, 20]
    assert "尚无回执" not in str(view["receipt"])
    assert final.rev == s.rev and final.no_progress_count == 2
    assert final.disclosed == s.disclosed and final.history == s.history
    assert desk.desk_view(restore(asdict(final))) == view
    with pytest.raises(ValueError, match="ALREADY_DONE"):
        desk.run(final, "feedback", number)


@pytest.mark.parametrize("index", range(4))
def test_market_is_stable_and_private(index):
    s = scenario("L-18@1", index)
    s = replace(s, disclosed=["order_ref"])
    assert desk.desk_view(s)["market"] is None
    s = desk.run(s, "lookup", desk.lookup_value(s))
    m = desk.desk_view(s)["market"]
    assert "报价核对" not in m["checks"]
    assert "新客券" not in str(m)
    assert m["skus"][0]["code"] == m["original"]
    assert all(sku["stock"] >= 0 and sku["price"] > 0 for sku in m["skus"])
    assert m == desk.desk_view(restore(asdict(s)))["market"]
    if index in (1, 2):
        assert m["paid"] == m["skus"][0]["price"]
    else:
        assert m["paid"] > m["skus"][0]["price"]
    if index == 2:
        assert m["skus"][1]["price"] < m["paid"]
    if index == 3:
        assert "已超过" in m["checks"]["付款记录"]
    from app.domain.t02 import public_summary

    assert public_summary(s) == {"order_ref": "T-68145"}


def test_shop_reply_checks_prices_and_recognizes_explanation():
    from app.adapters.bailian import Run
    from app.adapters.context import active_run
    from app.graph.runner import run_turn
    from app.domain import mentor, market

    s = scenario("L-18@1", 2)
    s.card["shop_prices"] = market.price_snapshot(2, 173, 123)
    s = replace(s, assisted=True, disclosed=list(s.card["required"]))
    s = desk.run(s, "lookup", "T-68145")
    s = desk.run(s, "submit", "T-68145", "核查商品规格", "站内消息")
    token = active_run.set(Run(None))
    try:
        good = "大号现在还是173元，小号才是123元，规格不同，退掉重拍大号不划算。"
        assert run_turn(s, good).state.end_reason == "resolved"
        bad = "大号现在123元，小号是173元，规格不同，不适用价保，我已提交核查。"
        wrong = run_turn(s, bad).state
        assert wrong.status == "active" and "price_conflict" in wrong.candidates
        assert "纠正" in mentor.advise(wrong).task
        assert run_turn(wrong, good).state.end_reason == "resolved"
        assert "price_conflict" not in market.check_explanation(
            s, "大号不是123元，小号才是123元", []
        )
        assert "price_conflict" in market.check_explanation(s, "173元是小号的价格", [])
        assert market.check_explanation(s, good, ["promise"]) == ["promise"]
        assert market.check_explanation(s, good, ["recognition_failed"]) == [
            "recognition_failed"
        ]
    finally:
        active_run.reset(token)
