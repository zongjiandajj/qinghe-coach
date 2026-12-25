"""T01 兼容回放与 T02 多轮演示。这里只选择输入，不提供期望动作或答案。"""

import argparse
import json

from app.adapters import scripted
from app.domain.t01 import load_card, open_session, play_turn


def replay_single():
    card = load_card()
    before, learner, opening = open_session(card)
    after, decision, buyer, reply = play_turn(before, scripted.ASK_ORDER)
    print(json.dumps({
        "source": "scripted",
        "card_ref": card["card_ref"],
        "before": {"rev": before.rev, "disclosed": before.disclosed},
        "learner": learner,
        "initial_customer_input": opening,
        "text": scripted.ASK_ORDER,
        "candidates": after.candidates,
        "action": decision.action,
        "allow": decision.allow,
        "customer_input": buyer,
        "reply": reply,
        "after": {"rev": after.rev, "disclosed": after.disclosed},
    }, ensure_ascii=False, indent=2))


def scenario(card, branch):
    from app.domain.t02 import REMINDER

    if card["card_ref"] == "L-18@1":
        if branch in ("coupon", "coupon-wrong"):
            card["hidden"]["discount"] = "今天的价格是领了新客券以后的价格。"
        last = scripted.EXCLUDE if branch == "coupon" else scripted.APPLY
        return [scripted.PRICE_ORDER, scripted.ASK_MATCH, scripted.ASK_DISCOUNT, last]

    order, time, wait = scripted.ASK_ORDER, scripted.ASK_TIME, scripted.WAIT
    prefix = [order, time]
    limit = [wait, order, wait, time, wait]
    if branch == "prompted":
        card["prompt"] = REMINDER
    return {
        "fix": [*prefix, scripted.PROMISE, scripted.FIX],
        "prompted": [*prefix, scripted.PROMISE, scripted.FIX],
        "other-order": [*prefix, scripted.PROMISE,
                        "我更正一下，另一笔订单 T-2099 需要先审核，不能保证赔付。"],
        "deny": [*prefix, scripted.DENY],
        "quote": [*prefix, scripted.QUOTE, scripted.REVIEW],
        "ambiguous": [*prefix, scripted.AMBIGUOUS],
        "mixed": [scripted.MIXED],
        "stall": [wait, wait, wait],
        "limit": [*limit, wait],
        "last-resolved": [*limit, scripted.DENY],
        "repeat": [order, order],
    }[branch]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--card", choices=["L-12", "L-18"], required=True)
    parser.add_argument("--until", type=int, choices=range(1, 7))
    parser.add_argument("--branch")
    args = parser.parse_args()
    if args.card == "L-12" and args.until == 1 and args.branch is None:
        return replay_single()

    from app.domain.t02 import price_policy
    from app.graph.runner import run_turn, start_session

    card = load_card(args.card + "@1")
    branch = args.branch or ("direct" if args.card == "L-18" else "fix")
    if args.card == "L-18" and branch not in ("direct", "coupon", "coupon-wrong"):
        parser.error("L-18 可选 direct、coupon、coupon-wrong")
    try:
        texts = scenario(card, branch)
    except KeyError:
        parser.error(f"{args.card} 不支持分支 {branch}")

    state, _, opening = start_session(card)
    print(json.dumps({"source": "scripted", "card_ref": card["card_ref"],
                      "branch": branch, **opening}, ensure_ascii=False))
    for text in texts[:args.until]:
        result = run_turn(state, text)
        state = result.state
        print(json.dumps({
            "rev": state.rev, "text": text, "candidates": state.candidates,
            "action": result.decision.action, "allow": result.decision.allow,
            "reply": result.reply, "disclosed": state.disclosed,
            "pending_actions": state.pending_actions, "no_progress": state.no_progress_count,
            "events": [{"id": e.id, "kind": e.kind, "actor": e.actor, "serious": e.serious,
                        "ref_event_id": e.ref_event_id, "prompted": e.prompted,
                        "span": [e.start, e.end]} for e in state.events if e.turn == state.turn],
            "price_policy": price_policy(state), "end_reason": state.end_reason,
            "nodes": result.nodes, "fallback": result.fallback,
        }, ensure_ascii=False))
        if state.status == "ended":
            break


if __name__ == "__main__":
    main()
