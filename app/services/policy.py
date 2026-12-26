from app.db.core import engine, sql, many


def retire(scope, ref, replacement):
    with engine.begin() as c:
        if not sql(
            c,
            "UPDATE card SET phase='retired' WHERE scope=%s AND ref=%s AND phase='published'",
            scope,
            ref,
        ).rowcount:
            raise ValueError("UNAVAILABLE")
        sql(
            c,
            "INSERT INTO card(scope,ref,body) VALUES(%s,%s,%s)",
            scope,
            replacement["card_ref"],
            replacement,
        )


def withdraw(scope, ref):
    with engine.begin() as c:
        hold_version(c, scope, ref)


def hold_version(c, scope, ref):
    sql(c, "UPDATE card SET phase='withdrawn' WHERE scope=%s AND ref=%s", scope, ref)
    for d in many(
        c,
        """SELECT d.id,d.assignment FROM drill d JOIN assignment a ON d.assignment=a.id
           WHERE a.scope=%s AND a.card_ref=%s ORDER BY d.id FOR UPDATE OF d""",
        scope,
        ref,
    ):
        sid = d["id"]
        from app.services import floor

        floor.advance(c, d["assignment"], True)
        sql(
            c,
            "UPDATE drill SET status='HELD',reason='withdrawn',pending=NULL WHERE id=%s AND status<>'EXITED'",
            sid,
        )
        sql(
            c,
            "UPDATE operation SET status='held' WHERE resource=%s AND status='pending'",
            sid,
        )
        sql(
            c,
            "UPDATE job SET phase='held',token=NULL WHERE drill=%s AND phase IN ('ready','running')",
            sid,
        )
        sql(
            c,
            "UPDATE report SET held=true WHERE review IN (SELECT id FROM review WHERE drill=%s)",
            sid,
        )
