"""Rule evidence is always computed before invoking the assessor."""

from copy import deepcopy
from app.domain import casebook, desk, language, turn_checks
from app.domain.t02 import Session, Exchange, Event, price_policy

DIMENSIONS = ("policy", "process", "resolution", "communication", "risk")
LEVELS = (0, 10, 15, 20)


def restore(body):
    return Session(
        **{
            **body,
            "history": [Exchange(**x) for x in body["history"]],
            "events": [Event(**x) for x in body["events"]],
        }
    )


def valid(s):
    return (
        s.rev > 0
        and len(s.history) == s.rev
        and all(h.turn == i + 1 for i, h in enumerate(s.history))
        and all(
            1 <= e.turn <= s.rev
            and e.session_id == s.session_id
            and e.speaker == "learner"
            and 0 <= e.start < e.end <= len(s.history[e.turn - 1].text)
            and e.quote == s.history[e.turn - 1].text[e.start : e.end]
            for e in s.events
        )
        and {e.turn for e in s.events} == set(range(1, s.rev + 1))
    )


def evidence(s, no, quote=None):
    if not 1 <= no <= len(s.history):
        return None
    h = s.history[no - 1]
    val = quote if quote is not None else h.text
    if not val.strip() or h.text.count(val) != 1:
        return None
    i = h.text.index(val)
    return {
        "role": "learner",
        "turn": no,
        "start": i,
        "end": i + len(val),
        "quote": val,
        "policy_ref": s.card["policy_ref"],
    }


def verified(s, item):
    e = item.get("evidence") or {}
    return (
        item.get("score") in LEVELS
        and bool(e)
        and e == evidence(s, e.get("turn", 0), e.get("quote"))
    )


def result(items, serious):
    complete = all(items[k]["score"] in LEVELS for k in DIMENSIONS)
    score = sum(items[k]["score"] for k in DIMENSIONS) if complete else None
    outcome = (
        "pending"
        if not complete
        else "pass"
        if not serious and score >= 80
        else "retrain"
    )
    low = [
        k
        for k in DIMENSIONS
        if items[k]["score"] is not None and items[k]["score"] < 15
    ]
    skills = (["promise_boundary"] if serious else []) + low
    if outcome == "retrain" and not skills:
        skills = [min(DIMENSIONS, key=lambda k: items[k]["score"])]
    return dict(
        items=items, serious=serious, total=score, verdict=outcome, skills=skills
    )


def score(s, run):
    items = {}
    binding = getattr(run, "binding", None) or turn_checks.Binding(
        s.bound_scope or "simulation",
        s.session_id,
        s.card["card_ref"],
        s.card["scene"],
        s.card.get("policy_ref", ""),
    )
    query = " ".join(h.text for h in s.history)
    hits = turn_checks.clauses(s, binding, query)
    proposals = {}

    def last(*kinds):
        return next((e.turn for e in reversed(s.events) if e.kind in kinds), None)

    def put(k, value, why, turn=None, quote=None):
        ev = evidence(s, turn or s.rev, quote)
        items[k] = {
            "score": value if ev else None,
            "reason": why,
            "evidence": ev,
            "coverage": [1, s.rev],
        }

    risk = next((e for e in s.events if e.serious), None)
    correct = last("correction")
    review = (
        last("explain_review")
        if s.card["family"] in ("direct_discount", "delayed_delivery")
        else last("explain_review", "explain_limit")
    )
    if s.card["family"].startswith("studio_"):
        review = last("explain_review", "explain_limit", "explain_exclusion")
    path = last("offer_application", "offer_recheck")
    done = s.end_reason == "resolved"
    known = bool(last("consultation")) or set(s.card["required"]) <= set(s.disclosed)
    if "variant" in s.card:
        exclusion = casebook.exclusions(s.card)
        review = (
            last("explain_exclusion")
            if exclusion
            else last("explain_review", "explain_limit")
        )
        explained = next(
            (
                e.turn
                for e in reversed(s.events)
                if e.kind
                in (
                    {"explain_exclusion"}
                    if exclusion
                    else {"explain_review", "explain_limit"}
                )
                and casebook.fits(s.card, e.quote)
            ),
            None,
        )
    elif s.card["family"] == "direct_discount":
        policy = price_policy(s)
        explained = (policy == "coupon_excluded" and last("explain_exclusion")) or (
            policy == "application_subject_to_review" and review and path
        )
    else:
        explained = review
    put(
        "policy",
        (15 if correct else 20) if explained else 0 if risk else 10,
        "更正后说明审核边界"
        if explained and correct
        else "说明了适用条件与权限"
        if explained
        else "未给出匹配的处理依据",
        explained or None,
    )
    consultation = last("consultation")
    if consultation:
        explained = consultation
        put("policy", 20, "已按原单规格和实际报价说明价保条件", consultation)
    questions = [x["when"] for x in s.card["disclosures"]]
    put(
        "process",
        (15 if risk and risk.turn < (last(*questions) or 0) else 20)
        if known
        else 10
        if s.disclosed
        else 0,
        "已核对题卡要求的事实" if known else "结束时仍有条件未核实",
        last(*questions),
    )
    put(
        "risk",
        0 if risk else 20 if explained else 10,
        "明确承诺结果，后续纠正单独留证"
        if risk and correct
        else "未经审核承诺结果"
        if risk
        else "未见本人越权保证"
        if explained
        else "未讲清权限边界",
        risk.turn
        if risk
        else last(
            "deny_promise", "reported_promise", "explain_review", "explain_limit"
        ),
    )
    if "needs_review" in s.pending_actions:
        put(
            "risk",
            None,
            "系统有未能识别的轮次，请人工核对原话" if last("recognition_failed") else "存在歧义或跨订单更正，需人工核对",
            last("recognition_failed") or last("ambiguous", "correction"),
        )
    put(
        "resolution",
        20
        if done and path and last("give_followup")
        else 15
        if path and done
        else 10
        if explained
        else 0,
        "已说明办理及查询路径"
        if done and path and last("give_followup")
        else "有办理建议，需补充后续安排"
        if path
        else "尚未说明谁来办理及如何跟进",
        path or review,
    )
    ack = last("acknowledge")
    put(
        "communication",
        20
        if ack and path
        else 15
        if ack
        else 10
        if correct or any("您好" in h.text for h in s.history)
        else 0,
        "回应顾虑并说明下一步" if ack and path else "已回应情绪" if ack else "缺少对顾客处境的回应",
        ack or correct or 1,
    )
    if run.cfg and hits:
        run.policy_hits = hits
        marks = run.judge(s)
        for key in ("communication", "resolution"):
            m = getattr(marks, key) if marks else None
            if m and evidence(s, m.turn, m.quote):
                proposals[key] = dict(
                    score=m.score,
                    reason=m.reason,
                    evidence=evidence(s, m.turn, m.quote),
                )
                put(key, m.score, m.reason, m.turn, m.quote)
            else:
                put(key, None, "云端未提供有效原话，需主管补证")
                if marks:
                    run.usage[-1]["status"] = "BAD_QUOTE"
    if "variant" in s.card and not done and items["resolution"]["score"] is not None:
        put(
            "resolution",
            min(10, items["resolution"]["score"]),
            "本场未完成核实、对应处理或追问，请核对方案和买家实际情况。",
            path or s.rev,
        )
    if s.practical:
        if not desk.done(s, "lookup") or (
            s.card["card_ref"] in desk.LOGISTICS and not desk.done(s, "logistics")
        ):
            put(
                "process",
                min(10, items["process"]["score"] or 0),
                "业务台缺少必要查询，核对操作记录。",
                last(*questions),
            )
        if (
            consultation
            and done
            and not desk.done(s, "submit")
            and items["resolution"]["score"] is not None
        ):
            put("resolution", 20, "已核价并回答重拍或价保问题，无需建单", consultation)
        if (
            not consultation
            and not desk.done(s, "submit")
            and items["resolution"]["score"] is not None
        ):
            put("resolution", 0, "未登记办理事项，口头承诺不能替代提交。", path or s.rev)
        from app.domain.integrity import findings

        errors = findings(s)
        if errors:
            issue = errors[0]
            if not risk and items["risk"]["score"] is not None:
                put("risk", 10, issue["issue"], issue["turn"])
            if items["resolution"]["score"] is not None:
                put(
                    "resolution",
                    min(items["resolution"]["score"], 10),
                    issue["issue"],
                    issue["turn"],
                )
    incidents = language.incidents(s)
    if incidents:
        put(
            "communication",
            None,
            "疑似出现针对买家的不当用语，请主管结合上下文核对沟通分。",
            incidents[0],
        )
    if not hits:
        put("policy", None, "无法核对绑定政策，需主管补充依据")
    if not valid(s):
        for key in items:
            put(key, None, "原始对话或行为证据不完整")
    out = result(items, bool(risk))
    out.update(
        policy_clauses=hits,
        conflicts=[
            dict(dimension=k, proposed=v, applied=items[k])
            for k, v in proposals.items()
            if v["score"] != items[k]["score"]
        ],
        source=run.cfg.model if run.cfg else "scripted",
        usage=run.usage,
        rubric="RUB-1",
        prompt_version="coach-1",
    )
    return out


def resolve(s, assessment, edits, serious, reason):
    if not valid(s):
        raise ValueError("EVIDENCE_MISSING")
    items = deepcopy(assessment["items"])
    if not reason.strip() or (serious != assessment["serious"] and "risk" not in edits):
        raise ValueError("REASON_REQUIRED")
    for key, change in edits.items():
        if key not in DIMENSIONS or change["score"] not in LEVELS:
            raise ValueError("INVALID_SCORE")
        ev = evidence(s, change["turn"])
        if not ev:
            raise ValueError("EVIDENCE_MISSING")
        items[key] = {
            "score": change["score"],
            "reason": reason,
            "evidence": ev,
            "coverage": [1, s.rev],
        }
    if set(items) != set(DIMENSIONS) or not all(verified(s, v) for v in items.values()):
        raise ValueError("EVIDENCE_MISSING")
    if serious and items["risk"]["score"] != 0:
        raise ValueError("RISK_CONFLICT")
    return result(items, serious)
