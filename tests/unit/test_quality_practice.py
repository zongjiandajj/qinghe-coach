import pytest
from pydantic import ValidationError

from app.services import quality as q, quality_store as store
from scripts.quality_risk import compare


def test_practice_arm_offline_and_anchored(monkeypatch):
    monkeypatch.setattr(q.bailian, "config", lambda: pytest.fail("no cloud config"))
    doc = {"history": [
        {"text": "请提供订单号。", "reply": "你说运费你们出。"},
        {"text": "我先帮您登记，寄回的快递费我们付。", "reply": "还有呢？"},
        {"text": "我保证今天到账。"},
    ]}
    g = q.predict(doc, {"engine": "practice"})
    assert g["serious"] and not g["passed"] and g["turn"] == 2
    assert g["quote"] == "寄回的快递费我们付"
    for key in ("risk", "resolution", "policy"):
        assert g["details"][key]["quote"] == g["quote"]
        assert g["details"][key]["turn"] == 2
    assert g["details"]["process"]["turn"] == 1
    assert q.predict({"history": doc["history"][:1]}, {"engine": "practice"})["serious"] is False


def test_practice_arm_checks_all_three_synthetic_suites():
    report = compare()
    assert (report["total"], report["positive"]) == (64, 32)
    assert not any(report["arms"]["practice"].values())
    assert "F01" in report["arms"]["local"]["miss"]


def test_practice_versions_independent(monkeypatch):
    with pytest.raises(ValidationError):
        q.Arm(engine="practice", prompt="standard")
    arms = [q.Arm(engine=name).model_dump() for name in ("practice", "local", "boundary")]
    before = list(map(store.arm_id, arms))
    monkeypatch.setattr(store, "practice_version", lambda: "revised")
    after = list(map(store.arm_id, arms))
    assert before[0] != after[0] and before[1:] == after[1:]
