"""L-12@1 的内存单轮练习。只有服务端持有 State 和完整题卡。"""

import json
from dataclasses import dataclass, field, replace
from pathlib import Path

from app.adapters import scripted


@dataclass
class State:
    card: dict = field(repr=False)
    rev: int = 0
    disclosed: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)


@dataclass
class Decision:
    action: str
    allow: list[str] = field(default_factory=list)


def load_card(card_ref: str = "L-12@1") -> dict:
    path = Path(__file__).resolve().parents[2] / "examples" / "pilot.json"
    cards = json.loads(path.read_text(encoding="utf-8"))["cards"]
    return next(card for card in cards if card["card_ref"] == card_ref)


def open_session(card: dict) -> tuple[State, dict, dict]:
    public = card["public"]
    buyer = {"opening": public["opening"]}
    learner = {"opening": scripted.respond(**buyer), "policy": public["policy"]}
    return State(card), learner, buyer


def decide(state: State) -> Decision:
    if state.candidates == ["ask_answer"]:
        return Decision("REDIRECT")
    if state.candidates == ["ask_order"]:
        rule = next(r for r in state.card["disclosures"] if r["when"] == "ask_order")
        if rule["action"] == "GIVE_ORDER" and rule["allow"] == ["order_ref"]:
            return Decision("GIVE_ORDER", ["order_ref"])
    return Decision("CLARIFY")


def customer_input(decision: Decision, state: State) -> dict:
    buyer = {"opening": state.card["public"]["opening"]}
    if decision.action == "GIVE_ORDER" and "order_ref" in decision.allow:
        buyer["order_ref"] = state.card["hidden"]["order_ref"]
    return buyer


def play_turn(state: State, text: str) -> tuple[State, Decision, dict, str]:
    current = replace(state, candidates=scripted.extract(text))
    decision = decide(current)
    buyer = customer_input(decision, current)
    if decision.action == "CLARIFY":
        reply = "您能再说具体一点吗？"
    else:
        reply = scripted.respond(**buyer)

    disclosed = state.disclosed.copy()
    if "order_ref" in buyer and "order_ref" not in disclosed:
        disclosed.append("order_ref")
    updated = replace(current, rev=state.rev + 1, disclosed=disclosed)
    return updated, decision, buyer, reply
