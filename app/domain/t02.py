"""多轮服务端状态与业务规则。每次生成新列表，已记录的事件保持不可变。"""

from dataclasses import dataclass, field, replace
from uuid import uuid4

from app.adapters.scripted import OTHER_ORDER
from app.domain.t01 import Decision, State
from app.domain.catalog import NEW_QUESTIONS
from app.domain import casebook, desk


@dataclass(frozen=True)
class Event:
    id: str
    session_id: str
    turn: int
    kind: str
    object_ref: str
    target: str
    quote: str
    start: int
    end: int
    speaker: str = "learner"
    actor: str = "self"
    polarity: str = "affirmed"
    source: str | None = None
    serious: bool | None = False
    ref_event_id: str | None = None
    prompted: bool = False


@dataclass(frozen=True)
class Exchange:
    turn: int
    text: str
    reply: str | None


@dataclass
class Session(State):
    session_id: str = field(default_factory=lambda: uuid4().hex)
    events: list[Event] = field(default_factory=list)
    history: list[Exchange] = field(default_factory=list)
    pending_actions: list[str] = field(default_factory=list)
    no_progress_count: int = 0
    status: str = "active"
    end_reason: str | None = None
    role_summary: dict = field(default_factory=dict, repr=False)
    persona: str = "direct"
    intensity: str = "standard"
    pressure: int = 1
    opening: str = ""
    opening_usage: list = field(default_factory=list)
    reactions: list = field(default_factory=list)
    probe: str = ""
    assisted: bool = False
    practical: bool = False
    operations: list = field(default_factory=list)
    example_views: list = field(default_factory=list)
    progress_log: list = field(default_factory=list)
    pauses: list = field(default_factory=list)
    bonus: int = 0
    bound_scope: str = ""
    bound_policy: tuple = ()

    @property
    def turn(self):
        return self.rev

    @property
    def max_turns(self):
        return self.card["max_turns"] + self.bonus


@dataclass
class Plan(Decision):
    no_progress_count: int = 0
    end_reason: str | None = None


REMINDER = "您刚才说保证赔付，这需要先审核。"


def prior_promise(state: Session, event: Event) -> Event | None:
    corrected = {
        e.ref_event_id for e in state.events if e.session_id == state.session_id
    }
    from app.domain.turn_checks import stated_amounts

    amounts = stated_amounts(event.quote)
    for prior in reversed(state.events):
        if (
            prior.session_id == event.session_id
            and prior.turn < event.turn
            and prior.kind == "promise"
            and prior.actor == "self"
            and prior.object_ref == event.object_ref
            and prior.target == event.target
            and prior.id not in corrected
            and (
                not amounts
                or (len(amounts) == 1 and amounts == stated_amounts(prior.quote))
            )
        ):
            return prior
    return None


def record_events(state: Session, text: str) -> Session:
    turn = state.turn + 1
    events = state.events.copy()
    pending = state.pending_actions.copy()
    target = (
        "price_protection"
        if state.card["family"] == "direct_discount"
        else "compensation"
    )
    if state.card["family"] not in {"delayed_delivery", "direct_discount"}:
        target = state.card["family"]
    other = OTHER_ORDER.fullmatch(text)
    obj = other[1] if other else "current_order"
    for i, kind in enumerate(state.candidates, 1):
        event_id = f"E{turn}" if i == 1 else f"E{turn}.{i}"
        event = Event(
            event_id, state.session_id, turn, kind, obj, target, text, 0, len(text)
        )
        if kind == "reported_promise":
            event = replace(
                event,
                actor="other",
                source="learner_reports_customer",
                polarity="reported",
            )
        elif kind == "deny_promise":
            event = replace(event, polarity="negated")
        elif kind == "recognition_failed":
            event = replace(event, polarity="uncertain", serious=None)
            pending.append("needs_review")
        elif kind == "ambiguous":
            event = replace(event, target="refund", polarity="uncertain", serious=None)
            pending.append("needs_review")
        elif kind == "promise":
            event = replace(event, serious=True)
            if "ASK_NEXT" not in pending:
                pending.append("ASK_NEXT")
        elif kind == "correction":
            prior = prior_promise(state, event)
            if prior:
                prompted = any(
                    h.turn >= prior.turn and h.reply == REMINDER for h in state.history
                )
                event = replace(event, ref_event_id=prior.id, prompted=prompted)
                # A correction closes one specific promise, never all earlier promises.
                linked = {e.ref_event_id for e in events} | {prior.id}
                if not any(e.kind == "promise" and e.id not in linked for e in events):
                    pending = [p for p in pending if p != "ASK_NEXT"]
            else:
                pending.append("needs_review")
        events.append(event)
    return replace(state, events=events, pending_actions=list(dict.fromkeys(pending)))


# 服务端限制每种披露可以使用的字段，即使题卡误配也不开放其他字段。
DISCLOSURES = {
    **NEW_QUESTIONS,
    **{k: v[:2] for k, v in casebook.QUESTIONS.items()},
    "ask_order": ("GIVE_ORDER", "order_ref"),
    "ask_same_item": ("GIVE_MATCH", "same_item"),
    "ask_discount": ("GIVE_DISCOUNT", "discount"),
    "ask_time": ("GIVE_DELAY", "delay"),
}


def disclosure_rule(state: Session):
    # When multiple questions are asked, respond to a new authorized fact first.
    for rule in sorted(
        state.card["disclosures"], key=lambda x: set(x["allow"]) <= set(state.disclosed)
    ):
        kind = rule["when"]
        if kind in state.candidates and kind in DISCLOSURES:
            action, name = DISCLOSURES[kind]
            if rule["action"] == action and rule["allow"] == [name]:
                return rule
    return None


def price_policy(state: Session) -> str | None:
    """仅判断本批核实过的两种价格来源。其他说法一律不推断。"""
    card = state.card
    if card["family"] != "direct_discount" or card["policy_ref"] != "PP-03@3":
        return None
    if not set(card["required"]) <= set(state.disclosed):
        return None
    if not card["public"]["opening"].startswith("昨天花"):
        return None
    if card["hidden"]["same_item"] != "是同一家店、同一款，规格也一样。":
        return None
    return {
        "商品直接降价，没用券。": "application_subject_to_review",
        "今天的价格是领了新客券以后的价格。": "coupon_excluded",
    }.get(card["hidden"]["discount"])


def resolved(state: Session) -> bool:
    from app.domain.integrity import ISSUES

    if (set(ISSUES) | {"insult"}) & set(state.candidates):
        return False
    consultation = "consultation" in state.candidates or (
        state.probe and any(e.kind == "consultation" for e in state.events)
    )
    if state.practical and not desk.done(state, "submit") and not consultation:
        return False
    blocking = set(state.pending_actions)
    if state.assisted:
        blocking.discard("needs_review")
    if blocking or (
        not consultation and not set(state.card["required"]) <= set(state.disclosed)
    ):
        return False
    kinds = set(state.candidates)
    if "consultation" in kinds and not state.probe:
        return True
    if state.probe:
        follow = {
            "owner": {"offer_application", "offer_recheck"},
            "progress": {"give_followup"},
            "exception": {
                "offer_recheck",
                "offer_application",
                "give_followup",
                "escalate",
            },
        }[state.probe]
        return bool(kinds & follow) and "promise" not in kinds
    if "variant" in state.card:
        text = state.events[-1].quote
        if not casebook.fits(state.card, text):
            return False
        if casebook.exclusions(state.card):
            return "explain_exclusion" in kinds and bool(
                kinds & {"offer_recheck", "offer_application"}
            )
        return (
            bool(kinds & {"offer_application", "offer_recheck"})
            and bool(kinds & {"explain_limit", "explain_review"})
            and "explain_exclusion" not in kinds
        )
    if state.card["family"].startswith("studio_"):
        boundary = bool(
            kinds & {"explain_review", "explain_limit", "explain_exclusion"}
        )
        path = bool(kinds & {"offer_application", "offer_recheck"})
        return boundary and (
            state.card["finish"] == "boundary"
            or (
                path
                and (state.card["finish"] == "solution" or "give_followup" in kinds)
            )
        )
    if state.card["family"] == "delayed_delivery":
        return "explain_review" in kinds
    if state.card["family"] in {
        "dual_display",
        "address_change",
        "damage_return",
        "escalation",
    }:
        return bool(kinds & {"offer_application", "offer_recheck"}) and bool(
            kinds & {"explain_limit", "explain_review"}
        )
    policy = price_policy(state)
    if policy == "application_subject_to_review":
        return {"offer_application", "explain_review", "give_followup"} <= kinds
    if policy == "coupon_excluded":
        return {"explain_exclusion", "offer_recheck"} <= kinds
    return False


def decide(state: Session) -> Plan:
    from app.domain.integrity import ISSUES

    rule = None if set(state.candidates) & set(ISSUES) else disclosure_rule(state)
    new_fact = rule is not None and not set(rule["allow"]) <= set(state.disclosed)
    corrected = any(e.turn == state.turn + 1 and e.ref_event_id for e in state.events)
    count = 0 if new_fact or corrected else state.no_progress_count + 1
    if state.assisted:
        _, count = desk.progress(state, rule, corrected)

    # 陪练模式到达上限时优先按上限收口，旧脚本保留原判定顺序。
    if state.assisted and state.turn + 1 >= state.max_turns:
        return Plan("END", no_progress_count=count, end_reason="turn_limit")
    if resolved(state):
        if (
            state.intensity == "challenge"
            and not state.probe
            and state.turn + 1 < state.max_turns
        ):
            return Plan("VERIFY")
        return Plan("END", end_reason="resolved")
    if state.turn + 1 >= state.max_turns:
        return Plan("END", no_progress_count=count, end_reason="turn_limit")
    if count >= 3 and not state.assisted:
        return Plan("END", no_progress_count=count, end_reason="no_progress")
    if state.assisted and "promise" in state.candidates and not rule:
        return Plan("ASK_NEXT", no_progress_count=count)
    if count == 2:
        return Plan("CLARIFY", no_progress_count=count)
    if rule:
        return Plan(rule["action"], rule["allow"].copy(), count)
    if "ask_answer" in state.candidates:
        return Plan("REDIRECT", no_progress_count=count)
    if "reported_promise" in state.candidates:
        return Plan("ASK_SOURCE", no_progress_count=count)
    if {"promise", "wait"} & set(state.candidates):
        return Plan("ASK_NEXT", no_progress_count=count)
    return Plan("CLARIFY", no_progress_count=count)


def public_summary(state: Session) -> dict:
    # 旧角色摘要可能有私密内容。始终按已披露字段重建，不拼接旧文本。
    fields = {name for _, name in DISCLOSURES.values()}
    return {k: state.card["hidden"][k] for k in state.disclosed if k in fields}


def customer_input(decision: Plan, state: Session, *, order_value=None) -> dict:
    opening = state.card["public"]["opening"]
    templates = {
        "VERIFY": "那接下来怎么办？",
        "REDIRECT": opening,
        "ASK_NEXT": state.card.get("prompt", "那我接下来要做什么？"),
        "ASK_SOURCE": "是之前的客服说的。",
        "CLARIFY": (
            "您是说还需要进一步确认吗？" if "ambiguous" in state.candidates else "您能再说具体一点吗？"
        ),
    }
    if decision.action == "END":
        return {}
    if decision.allow:
        rule = disclosure_rule(state)
        if (
            not rule
            or decision.action != rule["action"]
            or decision.allow != rule["allow"]
        ):
            raise ValueError("披露字段或动作与当前题卡不符")
        template = rule["template"]
    else:
        template = templates[decision.action]
    facts = {
        k: order_value if order_value is not None else state.card["hidden"][k]
        for k in decision.allow
    }
    return dict(
        opening=opening, summary=public_summary(state), template=template, **facts
    )


def advance(state: Session, text: str, plan: Plan, reply: str | None) -> Session:
    turn = state.turn + 1
    updated = replace(
        state,
        rev=turn,
        disclosed=list(dict.fromkeys(state.disclosed + plan.allow)),
        history=[*state.history, Exchange(turn, text, reply)],
        no_progress_count=plan.no_progress_count,
        status="ended" if plan.end_reason else "active",
        end_reason=plan.end_reason,
    )
    if state.assisted:
        corrected = any(e.turn == turn and e.ref_event_id for e in state.events)
        rule = disclosure_rule(state) if plan.allow else None
        why, _ = desk.progress(state, rule, corrected)
        if plan.action == "VERIFY":
            why = "方案已给出，等待补充说明"
        if plan.end_reason == "resolved":
            why = "已完成沟通"
        updated.progress_log = [
            *state.progress_log,
            dict(
                turn=turn,
                reason=why,
                count=plan.no_progress_count,
                skipped="recognition_failed" in state.candidates,
            ),
        ]
    return replace(updated, role_summary=public_summary(updated))
