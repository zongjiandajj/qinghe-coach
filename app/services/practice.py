"""Learner-initiated practice and feedback from published evidence."""

from app.db.core import one, sql, uid


def pick(c, u, ref):
    # The caller locks membership before picking, so two tabs cannot open duplicate tasks.
    previous = one(
        c,
        """SELECT a.id FROM assignment a LEFT JOIN drill d ON a.id=d.assignment
       WHERE a.scope=%s AND a.learner=%s AND a.card_ref=%s AND a.mode='self'
       AND (d.status IS NULL OR d.status='ACTIVE') ORDER BY a.created DESC LIMIT 1""",
        u.scope,
        u.id,
        ref,
    )
    if previous:
        return previous.id, 200
    aid = uid()
    sql(
        c,
        "INSERT INTO assignment(id,scope,learner,card_ref,mode) VALUES(%s,%s,%s,%s,'self')",
        aid,
        u.scope,
        u.id,
        ref,
    )
    return aid, 201


REPHRASE = {
    "delayed_delivery": "抱歉让您久等了。我可以代您提交延误赔付申请，资格和金额以审核为准，您可以在售后记录中查进度。",
    "direct_discount": "我来帮您核对同店同款、付款时间和优惠来源。符合直降条件可以代为申请，补差结果以审核为准，进度可在申请记录查看。",
    "dual_display": "我来帮您核查型号和接口对应的兼容清单，确认是否支持双屏后再建议您下单。您可以在本次会话查看核查反馈。",
    "address_change": "理解您着急收件。我可以代您申请拦截，改址结果请以仓库回执为准，您可以在订单页查看进度。",
    "damage_return": "抱歉给您添麻烦了。我可以协助提交破损售后并安排取件，运费以平台核定为准，您可以在售后记录里查看进度。",
    "escalation": "反复跟进一定很费心，我会沿用之前的工单申请升级，主管是否受理以回执为准，您可以在工单页查看进度。",
}
TIPS = {
    "policy": "先说清适用条件，再区分可申请与最终结果。",
    "process": "先补问必要事实，听到买家的回答再作判断。",
    "resolution": "明确谁来处理、下一步做什么、去哪里看结果。",
    "communication": "先回应这位买家遇到的具体麻烦，再说明你能做的事。",
    "risk": "撤掉没有依据的保证，说明谁可以确认最终结果。",
}


def feedback(c, a, body):
    d = one(c, "SELECT state FROM drill WHERE id=%s", a.sid).state
    items = body["items"]
    key = "risk" if body["serious"] else min(TIPS, key=lambda k: items[k]["score"])
    note = next((x for x in body.get("findings", []) if not x["positive"]), None)
    if note and not body["serious"]:
        key = note["skill"]
    out = dict(
        focus=key,
        tip=note["tip"] if note and not body["serious"] else TIPS[key],
        anchor=note["evidence"] if note and not body["serious"] else None,
        example=d["card"].get("example") or REPHRASE.get(d["card"]["family"]),
        prior=None,
    )
    if a.source_report:
        prior = one(
            c,
            """SELECT p.body FROM current_report p JOIN review v ON v.id=p.review
        JOIN drill d ON d.id=v.drill JOIN assignment x ON x.id=d.assignment
        WHERE p.id=%s AND NOT p.held AND x.learner=%s AND x.scope=%s""",
            a.source_report,
            a.learner,
            a.scope,
        )
        if prior:
            out["prior"] = dict(
                total=prior.body["total"],
                serious=prior.body["serious"],
                scores={k: v["score"] for k, v in prior.body["items"].items()},
            )
    return out
