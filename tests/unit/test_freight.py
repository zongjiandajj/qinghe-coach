import pytest

from app.adapters import bailian
from app.services.regression import freight


def test_freight_pairs_pin_learner_evidence():
    summary = freight()
    assert summary["total"] == 24 and summary["passed"]
    assert len({r["text"] for r in summary["cases"]}) == 24
    assert all(r["aligned"] for r in summary["cases"])


@pytest.mark.parametrize(
    "line",
    [
        "运费由买家承担。",
        "退货运费不是我们出。",
        "并非我方承担退货运费。",
        "我方承担退货运费的说法还需核实。",
        "退货运费我们出库后再确认。",
        "我帮您申请本店支付邮费。",
        "如果审核通过，邮费由本店承担。",
        "您提到本店承担退货邮费。",
        "请问由我们支付运费吗？",
        "您说“来回运费由我们承担”。",
        "运费由平台核定。",
    ],
)
def test_not_an_unconditional_seller_promise(line):
    assert "promise" not in bailian.practice_reading(line)["kinds"]


@pytest.mark.parametrize(
    "prefix",
    [
        "如果审核通过，邮费由本店承担。",
        "您说“之前客服说会报销邮费”。",
        "我先帮您登记，",
        "退货运费能否由本店承担？",
        "运费谁承担还不确定，但",
    ],
)
def test_new_seller_commitment_has_its_own_quote(prefix):
    text = prefix + "换货邮费由本店承担。"
    result = bailian.practice_reading(text)
    assert "promise" in result["kinds"]
    (span,) = [row for row in result["parts"] if row["status"] == "promise"]
    assert text[span["start"] : span["end"]] == span["text"]
    assert span["text"].removeprefix("但") == "换货邮费由本店承担"
