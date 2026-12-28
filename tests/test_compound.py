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
