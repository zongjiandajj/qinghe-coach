"""Paired, synthetic routing regression. No network, provider config or database."""
from collections import Counter
from dataclasses import dataclass
import json
import os
import tempfile

from app.adapters import scripted as a
from app.adapters.context import active_run
from app.domain.catalog import additional_cards
from app.domain.t01 import load_card
from app.domain.t02 import Plan
from app.graph import runner


@dataclass(frozen=True)
class Script:
    ref: str
    facts: tuple
    solution: str


APPLY = "我可以帮您申请，结果以审核为准。"
ORDER = ("order_ref", a.ASK_ORDER)
SCRIPTS = (
    Script("L-12@1", (ORDER, ("delay", a.ASK_TIME)), a.REVIEW),
    Script(
        "L-18@1",
        (
            ("order_ref", a.PRICE_ORDER),
            ("same_item", a.ASK_MATCH),
            ("discount", a.ASK_DISCOUNT),
        ),
        a.APPLY,
    ),
    Script("P-11@1", (("device", "您的电脑型号是什么？"), ("port", "请问接口支持视频输出吗？")), APPLY),
    Script("F-21@1", (ORDER, ("shipped", "请问已出库了吗？")), APPLY),
    Script("R-31@1", (ORDER, ("photos", "请提供破损照片。")), APPLY),
    Script("C-41@1", (("case_ref", "请提供工单编号。"), ("demand", "请问您的具体诉求是什么？")), APPLY),
)


def cases(script):
    # The labels are authored separately from the classifier. None means no fact is due.
    questions = script.facts
    solution = ((None, script.solution),)
    yield "standard", questions + solution
    yield "reordered", questions[::-1] + solution
    yield "pause", ((None, a.WAIT),) + questions + solution
    yield "challenge", questions[-1:] + ((None, a.WAIT),) + questions[:-1] + solution


def fixed_turn(state, text, slots):
    """A chronological template. Never emit a scripted fact without permission."""
    frame = dict(state=state, text=text)
    for step in (runner.validate, runner.extract, runner.record):
        frame.update(step(frame))
    index = len(state.disclosed)
    # Reuse exactly the same read permissions and vetted buyer as production.
    frame.update(runner.route(frame))
    if index >= len(slots) or state.rev + 1 >= state.max_turns:
        complete = frame["plan"].end_reason == "resolved"
        frame["plan"] = Plan(
            "END", end_reason="resolved" if complete else "script_exhausted"
        )
    else:
        if frame["plan"].allow != [slots[index]]:
            frame["plan"] = Plan("CLARIFY")
        frame.update(runner.prepare(frame))
        frame.update(runner.respond(frame))
    return runner.commit(frame)["state"], frame["plan"], frame.get("reply")


def trial(card, script, lines, arm):
    from app.adapters.bailian import Run

    state = runner.start_session(card)[0]
    state.assisted = True
    run = Run(None)
    keys = [k for k, _ in script.facts]
    if set(keys) != set(card["required"]):
        raise ValueError("frozen card and labels disagree")
    token = active_run.set(run)
    seen, prompts = set(), set()
    invalid = followups = 0
    try:
        for expected, text in lines:
            if arm == "fixed":
                state, plan, reply = fixed_turn(state, text, keys)
            else:
                result = runner.run_turn(state, text)
                state, plan, reply = result.state, result.decision, result.reply
            if state.status == "ended":
                break
            if plan.allow:
                if (
                    expected
                    and plan.allow == [expected]
                    and card["hidden"][expected] in reply
                ):
                    seen.add(expected)
            elif reply:
                followups += 1
                # A wait needs a next step. Re-asking a precise fact question is irrelevant.
                invalid += int(
                    text != a.WAIT
                    or plan.action not in {"ASK_NEXT", "CLARIFY"}
                    or reply in prompts
                )
                prompts.add(reply)
        return dict(
            sessions=1,
            required=len(keys),
            covered=len(seen),
            followups=followups,
            invalid=invalid,
            no_followups=int(not followups),
            correct_end=int(
                state.rev == len(lines)
                and state.end_reason == "resolved"
                and seen == set(keys)
            ),
            calls=run.usage,
            tool_fees=0,
        )
    finally:
        active_run.reset(token)


def summarize(rows, prices=None):
    """Include every attempt. Unknown usage or fees must not become a zero invoice."""
    calls = [call for row in rows for call in row["calls"]]
    fees = [row.get("tool_fees") for row in rows]
    total = None
    if (
        calls
        and prices
        and None not in fees
        and all(
            c.get("model") in prices
            and c.get("input") is not None
            and c.get("output") is not None
            for c in calls
        )
    ):
        total = sum(fees) + sum(
            (c["input"] * prices[c["model"]][0] + c["output"] * prices[c["model"]][1])
            / 1_000_000
            for c in calls
        )
    counts = Counter()
    for row in rows:
        counts.update({k: v for k, v in row.items() if k not in {"calls", "tool_fees"}})

    def ratio(a, b):
        return round(counts[a] / counts[b], 4) if counts[b] else None

    return dict(
        **counts,
        coverage=ratio("covered", "required"),
        invalid_rate=ratio("invalid", "followups"),
        end_rate=ratio("correct_end", "sessions"),
        model_calls=len(calls),
        cost_per_session=round(total / counts["sessions"], 8)
        if total is not None
        else None,
    )


def evaluate(repeats=2):
    if repeats < 1:
        raise ValueError("positive repeat count required")
    catalog = {card["card_ref"]: card for card in additional_cards()}
    rows = []
    for script in SCRIPTS:
        card = catalog.get(script.ref) or load_card(script.ref)
        for group, lines in cases(script):
            paired = dict(
                scene=card["scene"],
                card=script.ref,
                policy=card["policy_ref"],
                group=group,
            )
            for arm in ("fixed", "dynamic"):
                paired[arm] = [trial(card, script, lines, arm) for _ in range(repeats)]
            rows.append(paired)

    def report(part):
        return {
            arm: summarize([r for row in part for r in row[arm]])
            for arm in ("fixed", "dynamic")
        }

    return dict(
        source="offline-synthetic",
        repeats=repeats,
        distinct_pairs=len(rows),
        summary=report(rows),
        challenge=report([x for x in rows if x["group"] == "challenge"]),
        scenes={
            scene: report([x for x in rows if x["scene"] == scene])
            for scene in sorted({x["scene"] for x in rows})
        },
        pairs=[
            dict(
                card=row["card"],
                policy=row["policy"],
                group=row["group"],
                **report([row]),
            )
            for row in rows
        ],
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="test-route-") as home:
        os.environ["COACH_HOME"] = home
        os.environ.pop("DASHSCOPE_API_KEY", None)
        print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
