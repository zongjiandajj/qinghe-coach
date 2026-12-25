"""Every recommended business scene must be solvable with its assigned controls."""

from dataclasses import replace

import pytest
from app.adapters.bailian import Run
from app.adapters.context import active_run
from app.domain import casebook, desk, mentor
from app.graph.runner import start_session, run_turn
from app.services import growth


@pytest.mark.parametrize(
    "skill,ref",
    [(skill, code + "@1") for skill, pool in growth.POOLS.items() for code in pool],
)
def test_v09_each_pool(skill, ref):
    spec = casebook.BOOK[ref]
    for variant in range(4):
        base = dict(card_ref=ref, scene=spec.scene, family=spec.family)
        for challenge in (False, True):
            card = casebook.instantiate(base, variant, 45218)
            state = replace(
                start_session(card)[0],
                assisted=True,
                practical=growth.practical(skill),
                intensity="challenge" if challenge else "standard",
            )
            calls = Run(None)
            token = active_run.set(calls)
            try:
                for i in range(12):
                    # White-box test driver only. Exam clients cannot request a tip.
                    cue = mentor.advise(state, skill)
                    if i == 0 and skill == "communication":
                        assert "回应买家的处境" in cue.task
                    for k, value in state.card["hidden"].items():
                        if k not in state.disclosed:
                            assert value not in str(cue)
                    if cue.target:
                        state = desk.run(
                            state,
                            cue.target,
                            desk.lookup_value(state),
                            desk.ROUTES[ref][variant],
                            "售后记录",
                        )
                    else:
                        assert cue.sample
                        state = run_turn(state, cue.sample).state
                        if state.status == "ended":
                            break
                assert state.end_reason == "resolved", (
                    variant,
                    challenge,
                    state.history,
                )
                assert bool(state.probe) == challenge
                assert not any(
                    "growth_path" in str(item) or "growth_origin" in str(item)
                    for item in calls.buyer_inputs
                )
            finally:
                active_run.reset(token)


def test_v09_recent_five_and_exam_gate():
    reports = [
        dict(
            report_id=str(i),
            created=10 - i,
            scores=dict.fromkeys(growth.DIMENSIONS, 20),
            issues={},
            serious=False,
            stage=None,
            skill=None,
        )
        for i in range(6)
    ]
    reports[-1].update(
        serious=True, issues={"risk": {}}, scores=dict.fromkeys(growth.DIMENSIONS, 0)
    )
    stats = growth.diagnose(reports)
    assert stats["risk"]["hits"] == 0 and stats["risk"]["average"] == 20
    assert growth.choose_focus(reports, stats)[-1] == "steady"
    reports[1]["issues"] = {"process": {}}
    reports[0]["issues"] = {"policy": {}}
    reports[2]["issues"] = {"process": {}}
    assert growth.choose_focus(reports, growth.diagnose(reports))[0] == "process"
    exam = dict(
        reports[0],
        skill="process",
        stage=3,
        reason_ended="submitted",
        total=100,
        verdict="pass",
    )
    assert growth.outcome(exam) == dict(
        passed=False, next_stage=2, reasons=["考核未完成整场处理"]
    )
    exam.update(reason_ended="resolved", total=80)
    exam["scores"]["process"] = 15
    assert growth.outcome(exam)["passed"]
    exam.update(serious=True, verdict="retrain")
    assert (
        not growth.outcome(exam)["passed"] and growth.outcome(exam)["next_stage"] == 1
    )
