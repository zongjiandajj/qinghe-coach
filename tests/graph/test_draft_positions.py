import pytest

from app.domain import integrity
from app.domain.t02 import Session


def review(text, kinds=None):
    state = Session(
        card={"card_ref": "F-21@1", "required": ["order_ref"]}, practical=True
    )
    return integrity.draft_review(state, text, kinds or [])["issues"]


@pytest.mark.parametrize(
    "prefix",
    [
        "您说退款已到账，我来核查。",
        "我先核实“退款已到账，地址已经修改”。",
        "退款已到账吗？",
        "如果退款已到账，请核对流水。",
        "并非已经到账。",
        "您好🙂！",
        "请稍等。\n  ",
    ],
)
def test_find_only_current_speaker(prefix):
    text = prefix + "  退款已到账  。"
    (issue,) = review(text)
    assert [text[a:b] for a, b in issue["spans"]] == ["退款已到账"]
    assert "改址" not in issue["tip"] and "退款已到账" not in str(issue)


def test_each_issue_has_its_own_positions_in_original_draft():
    text = "  💬您好。  我已提交申请，仓库已拦截包裹。工单号Ｓ－ＡＢ１２。地址已修改。"
    issues = review(text)
    assert [[text[a:b] for a, b in issue["spans"]] for issue in issues] == [
        ["工单号Ｓ－ＡＢ１２"],
        ["我已提交申请"],
        ["仓库已拦截包裹", "地址已修改"],
    ]
    assert "改址" in issues[-1]["tip"] and "ＡＢ１２" not in str(issues)


def test_question_and_quoted_reply_are_not_candidates():
    assert not review("工单已回复吗？您提到“工单已回复”。")
    assert "spans" not in review("我保证。", ["promise"])[0]


def test_clause_positions_preserve_reported_speech_across_comma():
    text = "您说没收到货，仓库已经拦截。我已提交申请。"
    (issue,) = review(text)
    assert [text[a:b] for a, b in issue["spans"]] == ["我已提交申请"]
