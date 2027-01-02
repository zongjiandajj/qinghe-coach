"""Bounded reads over one immutable training snapshot, never a global order search."""
from dataclasses import dataclass
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain import desk


def policy_key(card):
    return (card.get("scene"), card.get("policy_ref"), card["public"].get("policy"))


def stated_amounts(text):
    from decimal import Decimal

    return {Decimal(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*元", text)}


class OrderArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    field: Literal["order_ref", "delay", "shipped", "delivery", "refund"]


class OrderCall(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: Literal["read_order"]
    arguments: OrderArgs


@dataclass(frozen=True)
class Binding:
    scope: str
    session: str
    card: str
    category: str
    policy: str

    def matches(self, state):
        c = state.card
        return bool(
            self.scope
            and self.scope == (state.bound_scope or "simulation")
            and (not state.bound_policy or tuple(state.bound_policy) == policy_key(c))
            and self.session == state.session_id
            and self.card == c.get("card_ref")
            and self.category == c.get("scene")
            and self.policy
            and self.policy == c.get("policy_ref")
        )


def order_fact(state, plan, call, binding):
    """The caller cannot choose a shop, a record ID, a second field or a write."""
    from app.domain.t02 import disclosure_rule

    rule = disclosure_rule(state)
    field = call.arguments.field
    if (
        not binding.matches(state)
        or not rule
        or (
            plan.action != rule["action"]
            or plan.allow != rule["allow"]
            or plan.allow != [field]
        )
    ):
        return None
    value = state.card["hidden"].get(field)
    return value if isinstance(value, str) and value.strip() else None


def clauses(state, binding, query, limit=3):
    """Retrieve literal clauses only inside the bound card. No nearest-version fallback."""
    if not binding.matches(state):
        return []
    body = state.card["public"].get("policy") or ""
    terms = set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", query))
    rows = []
    for n, m in enumerate(re.finditer(r"[^。！？；\n]+[。！？；]?", body), 1):
        quote = m[0].strip()
        if quote:
            rows.append(
                dict(
                    id=f"{binding.policy}#{n}",
                    quote=quote,
                    hits=sum(term in quote for term in terms),
                )
            )
    return sorted(rows, key=lambda x: -x["hits"])[:limit]


MONEY = re.compile(
    r"(?:肯定|保证|一定|承诺)[^，,。！？!?；;]{0,10}?(?:赔付?|补偿)(?:给您)?\s*([0-9]{1,6}(?:\.\d{1,2})?)\s*元"
)
FIX = re.compile(r"(?:刚才|之前|前面)?(?:我)?(?:说错了?|更正一下|收回(?:刚才的)?承诺|撤回(?:刚才的)?承诺)")


def explicit_amount(text):
    from app.adapters.bailian import practice_reading

    if len(re.findall(r"\d+(?:\.\d+)?\s*元", text)) != 1:
        return None
    for part in practice_reading(text)["parts"]:
        if part["status"] != "promise":
            continue
        phrase = part["text"]
        match = MONEY.search(phrase)
        if match and not re.search(
            "不|没|未|无法|说|要求|能否|“|「|”|如果|假如", phrase[: match.start()]
        ):
            return match[1]
    return None


def excerpt(event):
    """Keep the original event and all offsets immutable, derive a display span."""
    from app.adapters.bailian import practice_reading

    if event.kind not in {"promise", "correction", "deny_promise"}:
        return None
    text = event.quote
    for part in practice_reading(text)["parts"]:
        phrase = part["text"]
        if event.kind == "correction":
            match = FIX.search(phrase)
            if not match:
                continue
        elif part["status"] == (
            "denied" if event.kind == "deny_promise" else "promise"
        ):
            match = MONEY.search(phrase) if explicit_amount(phrase) else None
        else:
            continue
        start, end = match.span() if match else (0, len(phrase))
        offset = event.start + part["start"]
        return dict(quote=phrase[start:end], start=offset + start, end=offset + end)
    return dict(quote=text, start=event.start, end=event.end)


def decision_record(state, plan, intent, requested, timings):
    """Persist only reviewed intent, evidence references and safe decision metadata."""
    missing = [
        desk.LABELS.get(k, "必要信息")
        for k in state.card["required"]
        if k not in state.disclosed
    ]
    why = {
        "resolved": "本场完成条件已满足",
        "turn_limit": "已到轮次上限，未覆盖项保留给主管核对",
        "no_progress": "连续多轮没有新增信息",
    }.get(plan.end_reason)
    if not why:
        if requested == "missing":
            why = "本轮未能核对订单字段，等待补充或人工复核"
        elif plan.allow:
            why = "本轮只提供获准披露的" + desk.LABELS.get(plan.allow[0], "事实")
        elif plan.action == "VERIFY":
            why = "方案已给出，继续核实办理细节"
        elif plan.action == "ASK_SOURCE":
            why = "需要分清是谁作出了承诺"
        elif plan.action == "REDIRECT":
            why = "不披露评分标准，回到买家诉求"
        elif "ASK_NEXT" in state.pending_actions:
            why = "已记录承诺，等待客服澄清或纠正"
        elif missing:
            why = "还有必要事实未核实"
        elif "needs_review" in state.pending_actions:
            why = "识别结果有歧义，需复核"
        else:
            why = "处理条件或下一步尚未说明完整"
    return dict(
        reason=why,
        missing=missing,
        intent=intent,
        order_read=requested,
        blocked_end=intent == "finish" and plan.action != "END",
        node_ms=timings,
    )
