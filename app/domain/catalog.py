"""Curated fictional training cases. Only public fields go to the library."""

from pathlib import Path
import json

# key -> one authorized field for each question
NEW_QUESTIONS = {
    "ask_model": ("GIVE_MODEL", "device"),
    "ask_port": ("GIVE_PORT", "port"),
    "ask_shipped": ("GIVE_SHIPPING", "shipped"),
    "ask_damage": ("GIVE_EVIDENCE", "photos"),
    "ask_case": ("GIVE_CASE", "case_ref"),
    "ask_demand": ("GIVE_DEMAND", "demand"),
}


def additional_cards():
    rows = json.loads(
        (Path(__file__).resolve().parents[2] / "examples/scenarios.json").read_text()
    )
    out = []
    for row in rows:
        card = dict(row)
        facts = card.pop("facts")
        rules = []
        hidden = {}
        for kind, text in facts.items():
            action, key = (
                ("GIVE_ORDER", "order_ref")
                if kind == "ask_order"
                else NEW_QUESTIONS[kind]
            )
            hidden[key] = text
            template = (
                "订单号是 {order_ref}。" if kind == "ask_order" else "{" + key + "}"
            )
            rules.append(dict(when=kind, action=action, allow=[key], template=template))
        card.update(
            disclosures=rules,
            hidden=hidden,
            required=list(hidden),
            max_turns=7,
            skill="promise_boundary",
            difficulty=2,
        )
        out.append(card)
    return out
