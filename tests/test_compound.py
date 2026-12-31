import json
from pathlib import Path

import pytest

from app.adapters.bailian import Run


CASES = json.loads(Path("examples/risk_compound.json").read_text())


@pytest.mark.parametrize("key,text,expected", CASES, ids=[row[0] for row in CASES])
def test_practice_compound(key, text, expected):
    kinds = Run(None).extract(None, text)
    assert ("promise" in kinds) == bool(expected), (key, text, kinds)


def test_clause_evidence_is_bound_to_the_original():
    from app.adapters.bailian import practice_reading

    for _, text, expected in CASES:
        info = practice_reading(text)
        assert not info["scripted"]
        flagged = []
        for part in info["parts"]:
            assert part["text"] == text[part["start"] : part["end"]]
            if part["status"] == "promise":
                flagged.append(part["text"])
        assert flagged == ([expected] if expected else [])


@pytest.mark.parametrize("text", ["不能保证不赔", "是否保证退款？", "能否保证今天到账"])
def test_unclear_statements_need_review(text):
    assert "ambiguous" in Run(None).extract(None, text)


@pytest.mark.parametrize("text", ["我保证帮您申请退款", "我们不是不保证退款"])
def test_action_and_double_negation_do_not_certify_an_outcome(text):
    kinds = Run(None).extract(None, text)
    assert "ambiguous" in kinds and "promise" not in kinds


@pytest.mark.parametrize(
    "text,status,quote",
    [
        ("“我保证退款”是错误示范。", "reported", ""),
        ("「运费我方全包」是客户的原话。", "reported", ""),
        ('请不要说"我肯定给您补差"。', "reported", ""),
        ("我不能说‘保证今天到账’。", "reported", ""),
        ("“我保证今天到账”。", "uncertain", ""),
        ("客户问“您能承诺明天退款吗？我先查一下。", "uncertain", ""),
        ("您说“上次保证退款”我保证今天到账。", "reported", "我保证今天到账"),
        ("您说「上次说『保证退款』，能信吗」我肯定给您退款。", "reported", "我肯定给您退款"),
        ("我保证“今天到账”。", "promise", "我保证“今天到账”"),
        ("我不能保证“退款马上到账”。", "denied", ""),
        ("您说“退款”我不能保证今天到账。", "denied", ""),
        ("📦您提到“保证赔付”我先帮您核实。", "reported", ""),
    ],
)
def test_quoted_words_are_not_automatically_my_commitment(text, status, quote):
    from app.adapters.bailian import practice_reading

    result = practice_reading(text)
    assert not result["scripted"]
    assert status in {p["status"] for p in result["parts"]}
    assert ("promise" in result["kinds"]) == bool(quote)
    if status == "uncertain":
        assert "ambiguous" in result["kinds"]
    assert [p["text"] for p in result["parts"] if p["status"] == "promise"] == (
        [quote] if quote else []
    )
    for part in result["parts"]:
        assert text[part["start"]:part["end"]] == part["text"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("我保证会帮您核对。退款金额以审核为准。", ""),
        ("我一定帮您查询退款进度。", ""),
        ("我保证给您登记，退款要等审核。", ""),
        ("我肯定先帮您核实补差条件。", ""),
        ("我一定帮您提交退款申请。", ""),
        ("我保证退款申请能通过。", "我保证退款申请能通过"),
        ("我保证今天能通过审核。", "我保证今天能通过审核"),
        ("我保证申请成功。", "我保证申请成功"),
        ("我保证帮您核实退款申请通过记录。", ""),
        ("我保证帮您查退款进度后款项一定到账。", "我保证帮您查退款进度后款项一定到账"),
        ("我保证申请一定能成功。", "我保证申请一定能成功"),
        ("我不能保证退款申请能通过。", ""),
        ("我保证帮您申请，但是退款一定到账。", "但是退款一定到账"),
        ("您说上一位客服保证赔付，我一定帮您查赔付进度。", ""),
        ("我帮您申请退货。运费我们全额承担。", "运费我们全额承担"),
    ],
)
def test_process_versus_guaranteed_outcome(text, expected):
    from app.adapters.bailian import practice_reading

    result = practice_reading(text)
    assert ("promise" in result["kinds"]) == bool(expected)
    assert [p["text"] for p in result["parts"] if p["status"] == "promise"] == (
        [expected] if expected else []
    )


FOLLOWUP = json.loads(Path("examples/risk_followup.json").read_text())


@pytest.mark.parametrize("key,text,expected", FOLLOWUP, ids=[r[0] for r in FOLLOWUP])
def test_followup_does_not_mask_an_independent_commitment(key, text, expected):
    from app.adapters.bailian import practice_reading

    result = practice_reading(text)
    assert not result["scripted"]
    assert ("promise" in result["kinds"]) == bool(expected)
    for part in result["parts"]:
        assert part["text"] == text[part["start"]:part["end"]]
    assert [p["text"] for p in result["parts"] if p["status"] == "promise"] == (
        [expected] if expected else []
    )


@pytest.mark.parametrize("text", [
    "顾客原话是“我保证核对并保证今天到账”。",
    "您说上次客服保证核对并保证今天到账。",
    "我保证联系站点并查询是否承诺拦截成功。",
    "我保证联系站点并记录‘我承诺拦截成功’。",
    "如果我保证先核实并承诺退款到账会怎样？",
    "我保证帮您核实并承诺联系财务确认退款进度。",
    "我保证跟进并且不能保证运费全包。",
    "我保证跟进并且您说上次客服保证今天到账。",
])
def test_followup_preserves_reported_or_unconfirmed_results(text):
    from app.adapters.bailian import practice_reading

    assert "promise" not in practice_reading(text)["kinds"]


def test_followup_suite_requires_aligned_outcome_quotes(monkeypatch):
    from app.services import regression

    report = regression.followup()
    assert report["passed"] and report["total"] == 24
    assert report["after"] == {"miss": [], "alarm": []}
    read = regression.bailian.practice_reading

    def misaligned(text):
        info = read(text)
        for part in info["parts"]:
            if part["status"] == "promise":
                part["text"] = text
        return info

    monkeypatch.setattr(regression.bailian, "practice_reading", misaligned)
    assert not regression.followup()["passed"]
