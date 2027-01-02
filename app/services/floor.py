"""Training shifts. Author only from published scenarios, never from learner text."""

from dataclasses import asdict
import secrets
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app.db.core import one, many, sql, uid, engine
from app.domain import casebook, customer, desk
from app.graph.runner import start_session
from app.services.scoring import restore
from app.adapters import bailian as cloud
from app.services import observability as obs

TARGET = {"easy": 120, "normal": 75, "hard": 45}


class Seat(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ref: str
    variant: int = Field(ge=0, le=3)
    persona: Literal["warm", "careful", "hurried", "direct"]


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seats: list[Seat] = Field(min_length=3, max_length=3)


def difficulty(scores):
    if not scores:
        return "easy", "暂无正式成绩，先练习查证和答复"
    avg = sum(scores) / len(scores)
    level = (
        "hard"
        if len(scores) >= 3 and min(scores) >= 80 and avg >= 90
        else "normal"
        if avg >= 75
        else "easy"
    )
    return level, f"最近 {len(scores)} 场正式成绩平均 {avg:.1f} 分"


def profile(c, u):
    rows = many(
        c,
        """SELECT p.body->'total' AS score,p.body->'skills' AS skills
        FROM assignment a JOIN drill d ON d.assignment=a.id JOIN review v ON v.drill=d.id
        JOIN current_report p ON p.review=v.id WHERE a.scope=%s AND a.learner=%s AND NOT p.held AND NOT p.contested
        AND NOT a.cancelled AND d.status='PUBLISHED' ORDER BY p.created DESC LIMIT 3""",
        u.scope,
        u.id,
    )
    return difficulty(
        [r["score"] for r in rows if isinstance(r["score"], int)]
    ), sorted({x for r in rows for x in (r["skills"] or [])})


def design(cards, level, weak, run, recent):
    refs = list(cards)
    if run.cfg:
        result = run.request(
            "design",
            '设计三位不同场景的电商买家，结合难度和薄弱项，从目录选三个不同ref，避开上次同一ref和variant的组合。每位指定诉求分支variant和性格persona。仅返回 {"seats":[{"ref":"...","variant":0,"persona":"warm"}]}，三项。persona仅限warm、careful、hurried、direct。',
            {
                "难度": level,
                "薄弱项": weak,
                "上次": recent,
                "目录": {k: [r[0] for r in casebook.BOOK[k].rows] for k in refs},
            },
            Plan,
        )
        if (
            result
            and len({r.ref for r in result.seats}) == 3
            and all(
                r.ref in cards and recent.get(r.ref) != r.variant for r in result.seats
            )
        ):
            return result.seats, "AI 编排 · " + run.cfg.model
    rng = secrets.SystemRandom()
    rng.shuffle(refs)
    return [
        Seat(
            ref=k,
            variant=rng.choice([v for v in range(4) if recent.get(k) != v]),
            persona=rng.choice(list(customer.PERSONAS)),
        )
        for k in refs[:3]
    ], "本地编排" + (" · AI 方案未通过校验或调用失败" if run.cfg else "")


def prepare(c, u, requested):
    (level, reason), weak = profile(c, u)
    if requested != "auto":
        level, reason = requested, "手动选定难度"
    cards = {
        r["ref"]: r["body"]
        for r in many(
            c, "SELECT ref,body FROM card WHERE scope=%s AND phase='published'", u.scope
        )
        if r["ref"] in casebook.BOOK
    }
    recent = {
        r["ref"]: r["idx"]
        for r in many(
            c,
            """SELECT a.card_ref ref,(d.state->'card'->>'variant')::integer idx FROM assignment a JOIN drill d ON d.assignment=a.id
            WHERE a.scope=%s AND a.learner=%s AND a.mode='shift' ORDER BY a.created DESC LIMIT 3""",
            u.scope,
            u.id,
        )
    }
    return cards, level, reason, weak, recent


def build(u, cards, level, reason, weak, recent):
    run = cloud.Run(cloud.config())
    batch = uid()
    with obs.observe(u.scope, batch, "DESIGN"):
        seats, source = design(cards, level, weak, run, recent)
    rows = []
    for i, seat in enumerate(seats, 1):
        card = casebook.instantiate(
            cards[seat.ref], seat.variant, 10000 + secrets.randbelow(90000)
        )
        state, _, payload = start_session(card, scope=u.scope)
        s = customer.setup(
            state, seat.persona, "challenge" if level == "hard" else "standard"
        )
        s.assisted = s.practical = True
        author = cloud.Run(run.cfg)
        with obs.observe(u.scope, s.session_id, "OPEN", 0):
            s.opening, _ = author.buyer(
                payload,
                card["public"]["opening"],
                tone="opening",
                context=customer.visible_context(s, payload, "", "opening"),
                leak=lambda line: customer.private_leak(s, line, []),
                previous=[],
            )
        s.opening_usage = author.usage
        rows.append(
            (uid(), seat.ref, s, batch, i, level, source, reason, TARGET[level])
        )
    return rows


def insert(c, u, rows):
    for aid, ref, s, batch, i, level, source, reason, target in rows:
        sql(
            c,
            "INSERT INTO assignment(id,scope,learner,card_ref,mode) VALUES(%s,%s,%s,%s,'shift')",
            aid,
            u.scope,
            u.id,
            ref,
        )
        sql(
            c,
            "INSERT INTO drill(id,assignment,state) VALUES(%s,%s,%s)",
            s.session_id,
            aid,
            asdict(s),
        )
        sql(
            c,
            "INSERT INTO reception(assignment,batch,seat,level,source,rationale,target) VALUES(%s,%s,%s,%s,%s,%s,%s)",
            aid,
            batch,
            i,
            level,
            source,
            reason,
            target,
        )
    sql(
        c,
        "UPDATE reception SET admitted=statement_timestamp(),ready=statement_timestamp() WHERE batch=%s AND seat<=2",
        batch,
    )


def board(c, u):
    return many(
        c,
        """WITH latest AS (
      SELECT r.batch FROM assignment a JOIN reception r ON a.id=r.assignment
      WHERE a.scope=%s AND a.learner=%s AND a.mode='shift' ORDER BY a.created DESC LIMIT 1)
      SELECT r.assignment,r.seat,r.source,r.level,r.target,r.rationale,r.first_ms,r.last_ms,r.late,r.replies,
      d.rev,d.pending IS NOT NULL busy,d.id sid,d.state->'card'->>'title' title,
      CASE WHEN b.phase='withdrawn' OR a.cancelled THEN 'HELD' WHEN r.admitted IS NULL THEN 'QUEUED' ELSE d.status END status,
      CASE WHEN d.status='ACTIVE' AND d.pending IS NULL AND r.ready IS NOT NULL THEN greatest(0,floor(extract(epoch FROM clock_timestamp()-r.ready)))::int END waited,
      CASE WHEN r.admitted IS NOT NULL AND b.phase<>'withdrawn' THEN coalesce(t.body->>'reply',d.state->>'opening') END message,
      jsonb_array_length(coalesce(d.state->'operations','[]')) steps
      FROM latest l JOIN reception r USING(batch) JOIN assignment a ON a.id=r.assignment
      JOIN card b ON b.scope=a.scope AND b.ref=a.card_ref JOIN drill d ON d.assignment=a.id
      LEFT JOIN turn t ON t.drill=d.id AND t.seq=d.rev
      WHERE a.scope=%s AND a.learner=%s ORDER BY r.seat""",
        u.scope,
        u.id,
        u.scope,
        u.id,
    )


def sent(c, aid):
    sql(
        c,
        """WITH elapsed AS (SELECT assignment,least(2147483647,greatest(0,ceil(1000*extract(epoch FROM statement_timestamp()-ready))))::int ms
        FROM reception WHERE assignment=%s AND ready IS NOT NULL)
        UPDATE reception r SET first_ms=coalesce(first_ms,ms),last_ms=ms,replies=replies+1,
        late=late+(ms>target*1000)::int,ready=NULL FROM elapsed e WHERE e.assignment=r.assignment""",
        aid,
    )


def advance(c, aid, closed):
    if not closed:
        sql(c, "UPDATE reception SET ready=clock_timestamp() WHERE assignment=%s", aid)
        return
    sql(
        c,
        """UPDATE reception SET admitted=statement_timestamp(),ready=statement_timestamp()
        WHERE batch=(SELECT batch FROM reception WHERE assignment=%s) AND admitted IS NULL""",
        aid,
    )


def schedule(c, s):
    if desk.done(s, "feedback"):
        sql(c, "DELETE FROM dispatch_due WHERE drill=%s", s.session_id)
    elif desk.done(s, "submit"):
        seconds = 60 if desk.done(s, "receive") else 30
        sql(
            c,
            """INSERT INTO dispatch_due VALUES(%s,clock_timestamp()+%s*interval '1 second')
              ON CONFLICT(drill) DO UPDATE SET due=excluded.due""",
            s.session_id,
            seconds,
        )


def tick():
    with engine.begin() as c:
        row = one(
            c,
            """SELECT d.* FROM dispatch_due q JOIN drill d ON d.id=q.drill
            JOIN assignment a ON d.assignment=a.id JOIN card b ON a.scope=b.scope AND a.card_ref=b.ref
            WHERE q.due<=clock_timestamp() AND d.pending IS NULL AND b.phase<>'withdrawn' AND NOT a.cancelled
            ORDER BY q.due LIMIT 1 FOR UPDATE OF d SKIP LOCKED""",
        )
        if not row:
            return
        s = restore(row.state)
        if row.status != "ACTIVE":
            sql(c, "DELETE FROM dispatch_due WHERE drill=%s", row.id)
            return
        if s.no_progress_count >= 3:
            sql(
                c,
                "UPDATE dispatch_due SET due=clock_timestamp()+interval '5 seconds' WHERE drill=%s",
                row.id,
            )
            return
        s = desk.run(
            s,
            "feedback" if desk.done(s, "receive") else "receive",
            desk.lookup_value(s),
        )
        sql(c, "UPDATE drill SET state=%s WHERE id=%s", asdict(s), row.id)
        schedule(c, s)
