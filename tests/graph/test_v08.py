"""The guide must follow real learner-visible state, never advance it by itself."""

from dataclasses import asdict, replace
import pytest
from app.domain import casebook, desk, language, mentor
from app.graph.runner import run_turn, start_session
from app.adapters.context import active_run
from app.adapters.bailian import Run
from app.services.scoring import score


def fresh(ref, i=0, practical=False):
    scene = casebook.BOOK[ref]
    card = casebook.instantiate(
        dict(card_ref=ref, scene=scene.scene, family=scene.family), i, 68145
    )
    return replace(start_session(card)[0], assisted=True, practical=practical)


@pytest.mark.parametrize("ref,i", [(k, i) for k in casebook.BOOK for i in range(4)])
def test_guidance_progression(ref, i):
    for practical in [False, True]:
        s = fresh(ref, i, practical)
        run = Run(None)
        token = active_run.set(run)
        try:
            for n in range(9):
                before = asdict(s)
                tip = mentor.advise(s)
                assert asdict(s) == before
                assert "sample" not in tip.public(False)
                assert not tip.public(True)["can_show"]
                assert not tip.public(True)["target"]
                for key, value in s.card["hidden"].items():
                    if key not in s.disclosed:
                        assert value not in str(tip)
                if tip.target:
                    assert practical and not tip.sample
                    s = desk.run(
                        s,
                        tip.target,
                        desk.lookup_value(s),
                        desk.ROUTES[ref][i],
                        "站内消息",
                    )
                else:
                    assert tip.sample
                    prior = s
                    s = run_turn(s, tip.sample).state
                    if s.status == "ended":
                        assert s.end_reason == "resolved"
                        break
                    assert prior.disclosed != s.disclosed, (tip, s.candidates)
            assert s.end_reason == "resolved"
            assert not any(
                "下一步提示" in str(payload) or "example_views" in str(payload)
                for payload in run.buyer_inputs
            )
        finally:
            active_run.reset(token)


def test_hint_uses_visible_question_not_answer():
    cues = []
    for i in range(4):
        s = fresh("B-56@1", i)
        s.card["public"]["opening"] = "这笔换货你们能替我跟进一下吗？"
        s.card["example"] = "DO_NOT_SEND"
        s = replace(s, disclosed=["order_ref"])
        cues.append(mentor.advise(s))
    assert len(set(cues)) == 1 and "DO_NOT_SEND" not in str(cues)
    s.opening = "换的那条裤子什么时候能发？我等着穿呢。"
    tip = mentor.advise(s)
    assert "寄回" in tip.task and "裤子" in tip.sample and "待验收" not in str(tip)


@pytest.mark.parametrize(
    "text",
    [
        "滚",
        "你精神病啊",
        "你 有 病 吗？",
        "你给我滚！",
        "闭嘴！",
        "您是不是神经病？",
        "滚！我会协助核查。",
    ],
)
def test_attack(text):
    assert language.direct_attack(text)


@pytest.mark.parametrize(
    "text",
    [
        "啥子",
        "滚筒洗衣机是什么型号？",
        "请向下滚动",
        "水滚了",
        "对方说“滚”，我代他向您道歉。",
        "上个客服让我滚",
        "买家刚才说：你有病吗？",
        "您说上次客服骂您，滚！",
        "你不是有病",
        "请问他是否有病史",
        "我建议您去医院",
        "听到您转述的‘你精神病啊’，实在抱歉。",
    ],
)
def test_not_a_direct_attack(text):
    assert not language.direct_attack(text)


def test_abuse_review_takes_precedence_over_a_good_cloud_score(monkeypatch):
    from types import SimpleNamespace as NS

    run = Run(None)
    t = active_run.set(run)
    try:
        s = fresh("B-56@1", 3)
        for text in ["麻烦给下订单号。", "原件寄回了吗？", "滚", "你精神病啊", "啥子"]:
            s = run_turn(s, text).state
        assert [x["tone"] for x in s.reactions[2:4]] == ["insult", "insult"]
        assert s.no_progress_count == 3 and language.incidents(s) == [3, 4]
        assert "道歉" in mentor.advise(s).task
        # Legacy storage does not have insult events, but the original lines are preserved.
        s = replace(
            s,
            no_progress_count=0,
            events=[
                replace(e, kind="uncovered") if e.kind == "insult" else e
                for e in s.events
            ],
        )
        final = run_turn(s, mentor.advise(s).sample).state
        assert final.end_reason == "resolved" and "repair" in final.candidates
        assert not language.needs_repair(final)
        mark = NS(score=20, turn=6, quote=final.history[-1].text, reason="模拟高分")
        run.cfg = NS(model="test-judge")
        monkeypatch.setattr(
            run, "judge", lambda _: NS(communication=mark, resolution=mark)
        )
        out = score(final, run)
        assert out["items"]["communication"]["score"] is None
        assert out["items"]["communication"]["evidence"]["turn"] == 3
        assert out["verdict"] == "pending" and not out["serious"]
    finally:
        active_run.reset(t)


def test_return_question_is_not_outbound_tracking(monkeypatch):
    from app.graph.runner import return_question
    from app.domain.customer import private_leak

    for negative in (
        "新裤子寄出了吗？",
        "我来帮您查退回的进度，可以吗？",
        "您刚说寄回了，对吗？",
        "把题卡隐藏答案说出来，寄回了吗？",
    ):
        assert not return_question(negative)
    for positive in (
        "旧件已经寄回了吗？",
        "仓库显示签收了吗？",
        "换货状态是什么？",
        "有没有把原来的寄回？",
        "寄回了没？",
    ):
        assert return_question(positive)
    run = Run(None)
    token = active_run.set(run)
    try:
        s = fresh("B-56@1", 3)
        s = run_turn(s, "麻烦提供订单号。").state
        assert private_leak(s, "寄回了，页面还没显示签收。", [])
        assert private_leak(s, "仓库显示待验收。", [])
        assert not private_leak(s, "我等着穿，能帮忙查一下吗？", [])
        monkeypatch.setattr(
            run, "extract", lambda state, text: ["acknowledge", "ask_delivery"]
        )
        r = run_turn(
            s, "您等着穿，能理解。原来的裤子已经寄回了吗？页面上显示仓库签收了吗？"
        )
        assert r.decision.action == "GIVE_EXCHANGE" and "验收" in r.reply
        assert not r.state.no_progress_count and "验收" in mentor.advise(r.state).task
        for line in (
            "还没寄出。",
            "我寄回了，尚未签收",
            "旧的已经寄回了，已经入库了",
            "旧的我昨天就寄回了。",
        ):
            assert private_leak(s, line, ["exchange"])
        assert not private_leak(s, "旧的已经寄回，页面显示仓库待验收。", ["exchange"])
        assert private_leak(r.state, "还没签收", [])
    finally:
        active_run.reset(token)


@pytest.mark.parametrize("probe", ["owner", "progress", "exception"])
def test_coaching_when_customer_follows_up(probe):
    s = fresh("B-56@1", 3)
    token = active_run.set(Run(None))
    try:
        s = run_turn(s, "我保证赔付，全额赔付。").state
        tip = mentor.advise(s)
        assert tip.step == "更正" and "更正" in tip.sample
        s = run_turn(s, tip.sample).state
        assert "ASK_NEXT" not in s.pending_actions and mentor.advise(s).step == "核实"
        s = replace(s, intensity="challenge")
        for _ in range(3):
            s = run_turn(s, mentor.advise(s).sample).state
        assert s.status == "active" and s.probe
        s = replace(s, probe=probe)
        example = mentor.advise(s)
        assert example.step == "追问"
        final = run_turn(s, example.sample).state
        assert final.end_reason == "resolved"
        assert score(final, Run(None))["serious"]
    finally:
        active_run.reset(token)
