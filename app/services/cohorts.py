"""Training plans are derived from effective reports. No editable graduation flags."""

import re
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from app.db.core import engine, sql, one, many, uid
from app.domain.business import CATEGORY_BY_SCENE
from app.domain.casebook import BOOK


class Input(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)


class Enroll(Input):
    name: str = Field(min_length=2, max_length=48)
    learners: list[str] = Field(default_factory=list, max_length=30)
    newcomers: list[str] = Field(default_factory=list, max_length=30)
    practice: list[str] = Field(min_length=1, max_length=6)
    exam: str


class Attempt(Input):
    learner: str
    slot: int = Field(ge=1)
    previous: str = Field(max_length=48)


def ensure(ok, msg="NOT_FOUND", status=404):
    if not ok:
        raise HTTPException(status, msg)


def valid_name(name):
    return re.fullmatch(
        r"[\u3400-\u9fffA-Za-z0-9][\u3400-\u9fffA-Za-z0-9 ·_-]{0,47}", name
    ) and not re.search(r"\d{7}|sk-", name, re.I)


def issue(c, scope, gid, learner, slot, ref, exam, n):
    aid = uid()
    sql(
        c,
        """INSERT INTO assignment(id,scope,group_id,learner,slot,card_ref,mode,attempt)
          VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
        aid,
        scope,
        gid,
        learner,
        slot,
        ref,
        "final_exam" if exam else "cohort",
        n,
    )
    return aid


def enroll(c, u, data):
    refs = data.practice + [data.exam]
    learners = data.learners.copy()
    names = data.newcomers
    ensure(
        0 < len(learners) + len(names) <= 30
        and len(set(learners)) == len(learners)
        and len(set(refs)) == len(refs)
        and valid_name(data.name)
        and len(set(names)) == len(names)
        and all(valid_name(x) for x in names),
        "INVALID_PLAN",
        422,
    )
    sql(c, "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", "plan/" + u.scope)
    ensure(
        not one(
            c, "SELECT id FROM cohort WHERE scope=%s AND name=%s", u.scope, data.name
        ),
        "PLAN_EXISTS",
        409,
    )
    for ref in sorted(refs):
        ensure(
            ref in BOOK
            and one(
                c,
                "SELECT ref FROM card WHERE scope=%s AND ref=%s AND phase='published' FOR SHARE",
                u.scope,
                ref,
            ),
            "CARD_UNAVAILABLE",
            409,
        )
    for who in sorted(learners):
        ensure(
            one(
                c,
                "SELECT id FROM member WHERE id=%s AND scope=%s AND active AND role='learner' FOR SHARE",
                who,
                u.scope,
            )
        )
    for name in names:
        ensure(
            not one(
                c, "SELECT id FROM member WHERE scope=%s AND name=%s", u.scope, name
            ),
            "DUPLICATE_LEARNER",
            409,
        )
        who = "D-" + uid()
        sql(
            c,
            "INSERT INTO member(id,name,scope,role) VALUES(%s,%s,%s,'learner')",
            who,
            name,
            u.scope,
        )
        learners.append(who)
    gid = uid()
    sql(
        c,
        "INSERT INTO cohort(id,scope,name,owner) VALUES (%s,%s,%s,%s)",
        gid,
        u.scope,
        data.name,
        u.id,
    )
    for pos, ref in enumerate(refs, 1):
        final = pos == len(refs)
        sql(
            c,
            "INSERT INTO cohort_slot VALUES(%s,%s,%s,%s,%s)",
            u.scope,
            gid,
            pos,
            ref,
            final,
        )
        if not final:
            for who in learners:
                issue(c, u.scope, gid, who, pos, ref, False, 1)
    return dict(
        group_id=gid, learners=learners, assigned=len(learners) * len(data.practice)
    )


def summarize(c, u, gid, who=None):
    coach = u.role == "coach"
    g = one(
        c, "SELECT id,name,created FROM cohort WHERE id=%s AND scope=%s", gid, u.scope
    )
    ensure(g)
    slots = many(
        c,
        """SELECT t.pos,t.exam,t.card_ref,b.phase,b.body->>'scene' scene
         FROM cohort_slot t JOIN card b ON b.scope=t.scope AND b.ref=t.card_ref
         WHERE t.group_id=%s AND t.scope=%s ORDER BY t.pos""",
        gid,
        u.scope,
    )
    for t in slots:
        t["title"] = BOOK[t["card_ref"]].title
        t["category"] = CATEGORY_BY_SCENE[t["scene"]]
    selected = (who or "") if coach else u.id
    rows = many(
        c,
        """SELECT m.name,a.learner,a.id,a.slot,a.attempt,coalesce(d.status,'ASSIGNED') status,
        d.reason,p.id report_id,p.contested,p.body->'total' AS total,p.verdict,p.body->'serious' serious,
        p.body->'items' items,p.created
        FROM assignment a JOIN member m ON m.id=a.learner AND a.scope=m.scope
        LEFT JOIN drill d ON d.assignment=a.id LEFT JOIN review r ON r.drill=d.id
        LEFT JOIN current_report p ON p.review=r.id AND NOT p.held
        WHERE a.scope=%s AND a.group_id=%s AND (%s='' OR a.learner=%s) ORDER BY m.name,a.slot,a.attempt""",
        u.scope,
        gid,
        selected,
        selected,
    )
    ensure(rows)
    people, signals = {}, {}
    for r in rows:
        p = people.setdefault(
            r["learner"],
            dict(
                id=r["learner"],
                name=r["name"],
                slots=[dict(t, history=[]) for t in slots],
            ),
        )
        t = p["slots"][r["slot"] - 1]
        items = r.pop("items") or {}
        signals[r["id"]] = {
            k: dict(score=v["score"], turn=(v.get("evidence") or {}).get("turn"))
            for k, v in items.items()
            if v.get("score") is not None and v["score"] < 15
        }
        r["weak"] = list(signals[r["id"]])
        if t["phase"] == "withdrawn":
            r["status"] = "HELD"
        elif r["contested"]:
            r["status"] = "APPEAL"
        elif r["report_id"]:
            r["status"] = (
                "PASSED"
                if r["verdict"] == "pass"
                and r["reason"] == "resolved"
                and not r["serious"]
                else "REPEAT"
            )
        t["history"].append(r)
    for p in people.values():
        passed = 0
        for t in p["slots"]:
            latest = t["history"][-1] if t["history"] else {}
            t.update(
                status=latest.get("status", "LOCKED"),
                aid=latest.get("id", ""),
                score=latest.get("total"),
                attempt=latest.get("attempt", 0),
            )
            if t["phase"] == "withdrawn":
                t["status"] = "HELD"
            if not t["exam"] and t["status"] == "PASSED":
                passed += 1
        exam = p["slots"][-1]
        ready = passed == len(slots) - 1
        if ready and exam["status"] == "LOCKED":
            exam["status"] = "READY"
        p["done"] = passed
        p["ready"] = ready
        # None means ineligible. An empty mapping is an eligible report without lows.
        for t in p["slots"]:
            t["coaching"] = (
                signals[t["aid"]]
                if t["status"] in ("PASSED", "REPEAT") and (not t["exam"] or ready)
                else None
            )
        p["graduated"] = ready and exam["status"] == "PASSED"
        p["phase"] = (
            "毕业"
            if p["graduated"]
            else "题目撤回"
            if any(t["status"] == "HELD" for t in p["slots"])
            else "待复核"
            if any(t["status"] in ("APPEAL", "REVIEW_PENDING") for t in p["slots"])
            else "需补练"
            if any(t["status"] in ("EXITED", "REPEAT") for t in p["slots"])
            else "待考核"
            if ready
            else "训练中"
        )
    learners = list(people.values())
    totals = [
        p["slots"][-1]["score"]
        for p in learners
        if p["ready"] and p["slots"][-1]["status"] in ("PASSED", "REPEAT")
    ]
    first = [
        p["slots"][-1]["history"][0]
        for p in learners
        if p["ready"]
        and p["slots"][-1]["history"]
        and p["slots"][-1]["history"][0]["status"] in ("PASSED", "REPEAT")
    ]
    return dict(
        g,
        slots=slots,
        learners=learners,
        graduated=sum(p["graduated"] for p in learners),
        done=sum(p["done"] for p in learners),
        required=len(learners) * (len(slots) - 1),
        exam_count=len(totals),
        average=round(sum(totals) / len(totals), 1) if totals else None,
        first_pass=sum(r["status"] == "PASSED" for r in first),
        first_count=len(first),
    )


def can_exam(c, u, a):
    if a.mode == "final_exam":
        person = summarize(c, u, a.group_id, a.learner)["learners"][0]
        ensure(
            person["ready"] and person["slots"][-1]["aid"] == a.id, "EXAM_LOCKED", 409
        )


def register(router, user, coach, replay, finish):
    @router.get("/cohorts")
    def listing(u=Depends(user)):
        with engine.connect() as c:
            c.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            groups = many(
                c,
                """SELECT id FROM cohort g WHERE scope=%s AND
              (%s='coach' OR EXISTS (SELECT 1 FROM assignment a WHERE a.group_id=g.id AND a.learner=%s))
              ORDER BY created DESC""",
                u.scope,
                u.role,
                u.id,
            )
            return [summarize(c, u, g["id"]) for g in groups]

    @router.post("/cohorts")
    def new(data: Enroll, request: Request, u=Depends(coach)):
        with engine.begin() as c:
            op, old = replay(c, request, u, "enroll", u.scope, data)
            if old:
                return old
            return finish(c, op, enroll(c, u, data))

    @router.post("/cohorts/{gid}/attempt")
    def unlock(gid: str, data: Attempt, request: Request, u=Depends(user)):
        ensure(u.role == "coach" or u.id == data.learner)
        with engine.begin() as c:
            op, old = replay(c, request, u, "exam_attempt", gid, data)
            if old:
                return old
            ensure(
                one(
                    c,
                    "SELECT id FROM cohort WHERE scope=%s AND id=%s FOR UPDATE",
                    u.scope,
                    gid,
                )
            )
            p = summarize(c, u, gid, data.learner)["learners"][0]
            ensure(p["id"] == data.learner and data.slot <= len(p["slots"]))
            task = p["slots"][data.slot - 1]
            ensure(
                task["aid"] == data.previous
                and task["status"] in ("READY", "REPEAT", "EXITED"),
                "PLAN_UPDATED",
                409,
            )
            ensure(not task["exam"] or p["ready"], "EXAM_LOCKED", 409)
            ensure(
                one(
                    c,
                    "SELECT ref FROM card WHERE scope=%s AND ref=%s AND phase='published' FOR SHARE",
                    u.scope,
                    task["card_ref"],
                ),
                "CARD_UNAVAILABLE",
                409,
            )
            aid = issue(
                c,
                u.scope,
                gid,
                data.learner,
                data.slot,
                task["card_ref"],
                task["exam"],
                task["attempt"] + 1,
            )
            return finish(c, op, dict(assignment_id=aid))
