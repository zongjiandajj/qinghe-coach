"""One publication path for signed reviews, low-risk coaching and appeal decisions."""

from types import SimpleNamespace
import re

from app.db.core import one, many, sql, uid
from app.domain import language
from app.services import coaching, growth
from app.services.scoring import restore, valid, verified, resolve, DIMENSIONS


def manual_reason(a, s, assessment, turns):
    from app.domain.integrity import findings

    if assessment.get("conflicts"):
        return "模型建议与业务规则有分歧，请主管逐项复核"
    if findings(s):
        return "报价或办理陈述与当时记录不符，请主管核对"
    if a.mode == "final_exam":
        return "结训考核须由主管核对原话后签认"
    if a.growth_stage == 3:
        return "独立考核由主管确认"
    if a.mode == "retrain" or a.id == "A-01":
        return "入门演示和主管复训需要人工确认"
    if assessment["serious"] or any(
        e.serious or e.kind in {"promise", "ambiguous", "recognition_failed", "insult"}
        for e in s.events
    ):
        return "存在承诺、服务用语或识别疑点，需核对原话"
    if (
        language.incidents(s)
        or "needs_review" in s.pending_actions
        or "ASK_NEXT" in s.pending_actions
    ):
        return "服务用语或权限边界需要核对"
    if any(
        re.search(
            r"百分之百|包赔|(肯定|保证|一定|绝对|包你).{0,6}(赔|退|补|到|发|通过|到账|成功)|免审核|无需审核|直接全额退|身份证|银行卡|验证码|密码|1[3-9]\d{9}",
            h.text,
        )
        for h in s.history
    ):
        return "可能涉及承诺或敏感资料，请主管核对"
    if s.end_reason != "resolved":
        return "对话未完整解决，需主管判断实际处理情况"
    if (
        not valid(s)
        or set(assessment["items"]) != set(DIMENSIONS)
        or not all(verified(s, m) for m in assessment["items"].values())
    ):
        return "评分缺少可验证的客服原话"
    if len(turns) != s.rev or any(
        t["turn"] != h.turn or t["text"] != h.text or t["reply"] != h.reply
        for t, h in zip(turns, s.history)
    ):
        return "对话和证据不一致"
    if assessment["source"] == "scripted":
        return (
            ""
            if a.mode == "retry" and not any(t.get("usage") for t in turns)
            else "脚本演练仅提供建议分，请主管确认"
        )
    if not all(
        any(
            u["role"] == "extract" and u.get("status") == "ok"
            for u in t.get("usage", [])
        )
        for t in turns
    ):
        return "部分轮次缺少云端识别证据"
    if not any(
        u["role"] == "judge" and u["status"] == "ok" for u in assessment["usage"]
    ):
        return "评分服务未完成核验"
    calls = (
        s.opening_usage
        + assessment["usage"]
        + [op for t in turns for op in t.get("usage", [])]
    )
    if any(
        (u.get("status") != "ok" or u.get("fallback"))
        for u in calls
        if u["role"] != "coach"
    ):
        return "云端出现回退或未通过校验，请主管复核"
    if any(e.kind == "uncovered" for e in s.events):
        return "部分表达未能识别"
    return ""


def save(
    c, a, d, vid, rev, initial, out, reason, edits, reviewer, method, appeal_id=None
):
    out.update(
        reason=reason,
        source=initial["source"],
        usage=initial["usage"],
        edits=edits,
        review_rev=rev,
        initial=initial,
        event_ids=[e["id"] for e in d.state["events"]],
        policy_ref=d.state["card"]["policy_ref"],
        review_type=method,
    )
    if a.growth_stage:
        row = dict(
            out,
            skill=a.skill,
            stage=a.growth_stage,
            reason_ended=d.reason,
            scores={k: m["score"] for k, m in out["items"].items()},
        )
        row["issues"] = growth.issues(row)
        out["growth"] = growth.outcome(row)
    pid = appeal_id or uid()
    if appeal_id:
        if (
            sql(
                c,
                """UPDATE appeal SET decision=%s,reviewer=%s,decided=clock_timestamp()
              WHERE report=%s AND decision IS NULL""",
                out,
                reviewer,
                pid,
            ).rowcount
            != 1
        ):
            raise ValueError("STALE_REVIEW")
    else:
        sql(
            c,
            "INSERT INTO report(id,review,verdict,body,reviewer) VALUES(%s,%s,%s,%s,%s)",
            pid,
            vid,
            out["verdict"],
            out,
            reviewer,
        )
        sql(c, "UPDATE drill SET status='PUBLISHED' WHERE id=%s", d.id)
    sql(c, "UPDATE review SET rev=rev+1 WHERE id=%s", vid)
    result = dict(report_id=pid, verdict=out["verdict"], total=out["total"])
    if a.growth_stage:
        if appeal_id:
            # A reassessment can replace only the directly attached, unstarted next step.
            child = one(
                c,
                "SELECT id FROM assignment WHERE scheduled_by=%s AND NOT cancelled FOR UPDATE",
                pid,
            )
            if child and one(c, "SELECT id FROM drill WHERE assignment=%s", child.id):
                return result
            if child:
                sql(c, "UPDATE assignment SET cancelled=true WHERE id=%s", child.id)
            if one(
                c,
                """SELECT 1 FROM assignment WHERE learner=%s AND scope=%s AND mode='growth'
                      AND NOT cancelled AND created>%s""",
                a.learner,
                a.scope,
                a.created,
            ):
                return result
        if out["growth"]["next_stage"]:
            view, meta = growth.plan(c, a.scope, a.learner)
            if view["plan"]["assignment_id"] is None:
                aid = growth.schedule(c, a.scope, a.learner, view, meta)
                if aid:
                    sql(
                        c, "UPDATE assignment SET scheduled_by=%s WHERE id=%s", pid, aid
                    )
                    result["next_assignment_id"] = aid
    return result


def complete(c, a, d, vid, assessment):
    s = restore(d.state)
    turns = [
        r["body"]
        for r in many(c, "SELECT body FROM turn WHERE drill=%s ORDER BY seq", d.id)
    ]
    reason = manual_reason(a, s, assessment, turns)
    out = None
    if not reason:
        try:
            out = resolve(s, assessment, {}, False, "逐项核验原话")
            tags = [
                SimpleNamespace(code=k, turn=n)
                for k, n in coaching.suggest(s, assessment).items()
            ]
            coaching.attach(s, out, tags)
        except ValueError:
            reason = "评分或标签需要人工确认"
    assessment = dict(assessment, routing_reason=reason)
    sql(
        c,
        "INSERT INTO review(id,drill,assessment) VALUES(%s,%s,%s)",
        vid,
        d.id,
        assessment,
    )
    if reason:
        sql(c, "UPDATE drill SET status='REVIEW_PENDING' WHERE id=%s", d.id)
        return
    local = assessment["source"] == "scripted"
    note = (
        "脚本重练已完成，分数仅供练习对比。"
        if local
        else "系统核对了本场五项评分的原话和风险记录，未发现须转人工的情形。如有异议，可申请主管复核。"
    )
    save(c, a, d, vid, 0, assessment, out, note, {}, None, "rules" if local else "auto")
