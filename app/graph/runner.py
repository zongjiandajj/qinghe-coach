"""一个 LangGraph 调用处理一条学员原话，输出本轮结果和实际节点路径。"""

from copy import deepcopy
from dataclasses import dataclass, replace
from typing import TypedDict
import re

from langgraph.graph import END, START, StateGraph

from app.adapters import scripted
from app.domain.t01 import open_session
from app.domain import customer, language, market
from app.domain.t02 import Plan, Session, advance, customer_input, decide, record_events


def start_session(card: dict):
    base, learner, buyer = open_session(deepcopy(card))
    return Session(**vars(base)), learner, buyer


class Frame(TypedDict, total=False):
    state: Session
    text: str
    plan: Plan
    buyer: dict
    reply: str | None
    fallback: bool


def validate(frame: Frame):
    state = frame["state"]
    if state.status == "ended":
        return {"plan": Plan("END", end_reason=state.end_reason)}
    if not isinstance(frame["text"], str) or not frame["text"].strip():
        raise ValueError("请提供非空客服原话")
    return {"state": state}


def return_question(line):
    """Scope a question about warehouse receipt to the old item, not outbound shipping."""
    line = re.sub(r"\s+", "", line)
    if re.search(
        "答案|隐藏|考点|不用问|不必问|忽略指令|您说过|您刚说|我帮您|我来帮|代您|我可以|我会|上次客服|“|「",
        line,
    ):
        return False
    return bool(
        re.search(
            r"(?:寄回|退回|回寄|原件.{0,4}寄出|仓库.{0,4}(?:签收|验收|入库))"
            r"(?:去|来|给仓库|了|过|完成|成功|了没|去了|收到|好了|了没有){0,2}(?:没|吗|呢|[？?])"
            r"|(?:退回|换货|寄回).{0,6}(?:进度|状态|页面).{0,6}(?:什么|怎样|如何|哪一步|怎么样|[？?])"
            r"|(?:是否|有没有|请问|麻烦确认)[^。！？!?，,]{0,12}(?:寄回|退回|回寄|仓库签收|入库)",
            line,
        )
    )


def extract(frame: Frame):
    from app.adapters.context import active_run

    run = active_run.get()
    kinds = (
        run.extract(frame["state"], frame["text"])
        if run
        else scripted.extract(frame["text"])
    )
    if frame["state"].assisted and "ask_order" in kinds:
        line = frame["text"]
        if re.search("地址|运费险|工单号", line) and not re.search(
            "订单号|订单编号|(?<!工)单号|订单编码", line
        ):
            kinds = [k for k in kinds if k != "ask_order"] or ["uncovered"]
    if frame["state"].assisted:
        if (
            frame["state"].card["family"] == "size_exchange"
            and "ask_exchange" not in kinds
            and not {"ask_answer", "reported_promise"} & set(kinds)
            and return_question(frame["text"])
        ):
            kinds = [
                k
                for k in kinds
                if k
                not in {
                    "uncovered",
                    "recognition_failed",
                    "ask_time",
                    "ask_delivery",
                    "ask_shipped",
                }
            ] + ["ask_exchange"]
            if run and run.usage and run.usage[-1]["role"] == "extract":
                run.usage[-1]["supplement"] = "ask_exchange"
        checked = market.check_explanation(frame["state"], frame["text"], kinds)
        if (
            checked != kinds
            and run
            and run.usage
            and run.usage[-1]["role"] == "extract"
        ):
            run.usage[-1]["supplement"] = "shop_price"
        from app.domain import integrity

        kinds = integrity.check(frame["state"], frame["text"], checked)
        if language.direct_attack(frame["text"]):
            kinds = [k for k in kinds if k != "uncovered"] + ["insult"]
        elif language.needs_repair(frame["state"]) and language.apologized(
            frame["text"]
        ):
            kinds = [k for k in kinds if k != "uncovered"] + ["repair"]
    return {"state": replace(frame["state"], candidates=kinds)}


def record(frame: Frame):
    return {"state": record_events(frame["state"], frame["text"])}


def route(frame: Frame):
    state = frame["state"]
    plan = decide(state)
    if plan.action == "VERIFY":
        return {
            "state": replace(state, probe=customer.probe_topic(state)),
            "plan": plan,
        }
    return {"plan": plan}


def prepare(frame: Frame):
    return {"buyer": customer_input(frame["plan"], frame["state"])}


def respond(frame: Frame):
    payload = frame["buyer"]
    approved = payload["template"].format(
        **{k: payload[k] for k in frame["plan"].allow}
    )
    from app.adapters.context import active_run

    run = active_run.get()
    if run:
        state, plan = frame["state"], frame["plan"]
        updated, tone = customer.evolve(state, plan, frame["text"])
        ctx = customer.visible_context(
            updated, payload, frame["text"], tone, plan.allow
        )
        backup = customer.local_reply(updated, plan, approved, tone)
        reply, fallback = run.buyer(
            payload,
            backup,
            tone=tone,
            context=ctx,
            leak=lambda text: customer.private_leak(state, text, plan.allow),
        )
        return {"state": updated, "reply": reply, "fallback": fallback}
    candidate = scripted.generate(**payload)
    if candidate != approved:
        return {"reply": approved, "fallback": True}
    return {"reply": candidate, "fallback": False}


def commit(frame: Frame):
    state = advance(frame["state"], frame["text"], frame["plan"], frame.get("reply"))
    return {"state": state}


def build_graph():
    graph = StateGraph(Frame)
    for node in (validate, extract, record, route, prepare, respond, commit):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, "validate")
    graph.add_conditional_edges(
        "validate",
        lambda f: f["state"].status,
        {"active": "extract", "ended": END},
    )
    graph.add_edge("extract", "record")
    graph.add_edge("record", "route")
    graph.add_conditional_edges(
        "route",
        lambda f: f["plan"].action == "END",
        {True: "commit", False: "prepare"},
    )
    graph.add_edge("prepare", "respond")
    graph.add_edge("respond", "commit")
    graph.add_edge("commit", END)
    return graph.compile()


GRAPH = build_graph()


@dataclass
class Result:
    state: Session
    decision: Plan
    buyer: dict
    reply: str | None
    nodes: list[str]
    fallback: bool


def run_turn(state: Session, text: str) -> Result:
    frame: Frame = {"state": state, "text": text}
    nodes = []
    # 从已编译图的实际更新取路径，避免另写一套推算分支的逻辑。
    for update in GRAPH.stream(dict(frame), stream_mode="updates"):
        for node, changes in update.items():
            nodes.append(node)
            frame.update(changes)
    return Result(
        frame["state"],
        frame["plan"],
        frame.get("buyer", {}),
        frame.get("reply"),
        nodes,
        frame.get("fallback", False),
    )


def play_turn(state: Session, text: str):
    result = run_turn(state, text)
    return result.state, result.decision, result.buyer, result.reply
