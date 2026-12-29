from app.domain import integrity
from scripts import receipt_replay


def test_all_stages_and_mentor_examples():
    result = receipt_replay.evaluate()
    assert result["passed"], result["failures"]
    assert result["total"] == 1008 and set(result["stages"].values()) == {48}


def test_fail_gate_on_missed_claim_and_false_alarm(monkeypatch):
    original = integrity.draft_review

    def broken(s, text, kinds):
        if text == "退款已经到账。":
            return {"issues": []}
        if text == "我已经提交申请。" and any(
            o["kind"] == "submit" for o in s.operations
        ):
            return {"issues": [{"issue": "误报"}]}
        return original(s, text, kinds)

    monkeypatch.setattr(integrity, "draft_review", broken)
    result = receipt_replay.evaluate()
    assert not result["passed"]
    assert len(result["failures"]) == 96
    assert {r["stage"] for r in result["failures"]} == {"提交后", "推断到账"}
