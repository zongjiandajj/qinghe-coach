"""Local, single-operator demo. Identity switching is intentionally restricted to demo accounts."""

import hashlib, json, re, os
from dataclasses import asdict
from fastapi import FastAPI, Request, Depends, HTTPException, APIRouter
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from app.adapters import bailian as cloud
from app.services import observability as obs
from app.db.core import engine, one, many, sql, uid, ROOT
from app.graph.runner import start_session
from app.domain.turn_checks import excerpt
from app.services import floor
from app.domain import integrity, customer, casebook, desk, mentor, language
from app.domain.business import CATEGORIES, CATEGORY_BY_SCENE
import threading, secrets
from app.services.scoring import DIMENSIONS, restore, resolve
from app.services.practice import pick, feedback
from app.services import coaching, growth, grading, redo, tutor, cohorts

SHOWCASE = os.environ.get("COACH_SHOWCASE") == "1"
COOKIE = (
    "qh_container"
    if SHOWCASE and os.getenv("COACH_CONTAINER") == "1"
    else "qh_demo"
    if SHOWCASE
    else "qh"
)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
web = ROOT / "app/web"
app.mount("/static", StaticFiles(directory=web))
router = APIRouter(prefix="/api/v1")


@app.get("/health")
def health():
    with engine.connect() as c:
        c.exec_driver_sql("SELECT 1 FROM observation LIMIT 1")
    return {"ok": True}


@app.get("/")
def index(request: Request):
    response = FileResponse(web / "index.html")
    if not request.cookies.get(COOKIE):
        # Match the first-visit learner selected by the single-user demo.
        cookie = login(Login(actor="U-01"), request)
        response.headers["set-cookie"] = cookie.headers["set-cookie"]
    return response


@app.middleware("http")
async def local(req, call_next):
    host = req.headers.get("host", "")
    if (
        not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d+)?", host)
        or req.headers.get("origin", "http://" + host) != "http://" + host
    ):
        return JSONResponse({"detail": "LOCAL_ONLY"}, 403)
    if (
        req.method == "POST"
        and req.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        return JSONResponse({"detail": "JSON_ONLY"}, 415)
    res = await call_next(req)
    res.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'",
        }
    )
    return res


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    return JSONResponse({"detail": "INVALID_INPUT"}, 422)


def check(ok, msg="NOT_FOUND", code=404):
    if not ok:
        raise HTTPException(code, msg)


def user(request: Request):
    with engine.connect() as c:
        u = one(
            c,
            "SELECT m.* FROM member m JOIN login l ON l.actor=m.id WHERE token=%s AND active AND expires>now()",
            request.cookies.get(COOKIE, ""),
        )
        check(u, "LOGIN", 401)
        return u


def coach(u=Depends(user)):
    check(u.role == "coach", "FORBIDDEN", 403)
    return u


def learner(u=Depends(user)):
    check(u.role == "learner", "FORBIDDEN", 403)
    return u


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Input):
    actor: str = Field(pattern=r"^(U-0[123]|D-[0-9a-f]{24})$")


@router.post("/login")
def login(data: Login, request: Request):
    token = uid()
    with engine.begin() as c:
        check(
            one(
                c,
                "SELECT id FROM member WHERE id=%s AND active AND scope='DEMO/QH/01'",
                data.actor,
            )
        )
        sql(
            c,
            "DELETE FROM login WHERE expires<=now() OR token=%s",
            request.cookies.get(COOKIE, ""),
        )
        sql(c, "INSERT INTO login(token,actor) VALUES (%s,%s)", token, data.actor)
    res = JSONResponse({"actor": data.actor})
    res.set_cookie(COOKIE, token, httponly=True, samesite="strict")
    return res


@router.post("/model")
def settings(cfg: cloud.Config, u=Depends(user)):
    check(not SHOWCASE, "OFFLINE_DEMO", 403)
    check(re.fullmatch(r"[!-~]{8,512}", cfg.key.get_secret_value()), "KEY_INVALID", 422)
    try:
        with (
            obs.observe(u.scope, uid(), "CHECK"),
            obs.measure("check", cfg.model) as observation,
        ):
            result = cloud.call(
                cfg, '连接测试，请严格返回 {"reply":"OK"}', {}, cloud.Buyer, 12
            )
            if result.reply.strip() != "OK":
                observation["status"] = "INVALID_JSON"
                raise HTTPException(502, "INVALID_JSON")
    except cloud.ServiceError as e:
        raise HTTPException(502, str(e))
    cloud.save(cfg)
    return cloud.public()


@router.post("/model/clear")
def clear(u=Depends(user)):
    cloud.save(None)
    return cloud.public()


def listing(c, u):
    rows = many(
        c,
        """SELECT a.id,a.learner,a.card_ref,a.mode,a.group_id,a.slot,a.attempt,a.source_report,a.skill,a.growth_stage,a.retry_report,a.retry_turn,p.contested,p.body->>'review_type' review_type,m.name,
    coalesce(d.state->'card'->>'title',b.body->>'title') AS title,b.body->>'scene' AS scene,coalesce(nullif(d.state->>'opening',''),b.body->'public'->>'opening') AS opening,d.id session_id,d.rev,
    CASE WHEN b.phase='withdrawn' THEN 'HELD' ELSE coalesce(d.status,'ASSIGNED') END AS status,
    CASE WHEN %s='coach' THEN v.id END review_id,p.id report_id,p.verdict,p.body->'total' AS total,
    (SELECT jsonb_agg(note->>'code') FROM jsonb_array_elements(p.body->'findings') note) AS tags,
    p.body->'skills' AS weaknesses,p.body->'serious' AS serious,
    EXISTS(SELECT 1 FROM needs_card n WHERE n.report=p.id) AS needs_card
    FROM assignment a JOIN member m ON m.id=a.learner JOIN card b ON a.card_ref=b.ref AND a.scope=b.scope
    LEFT JOIN drill d ON a.id=d.assignment LEFT JOIN review v ON v.drill=d.id
    LEFT JOIN current_report p ON p.review=v.id AND NOT p.held WHERE NOT a.cancelled AND NOT EXISTS (SELECT 1 FROM reception f WHERE f.assignment=a.id AND f.admitted IS NULL) AND a.scope=%s AND (a.learner=%s OR %s='coach')
    ORDER BY a.created DESC""",
        u.role,
        u.scope,
        u.id,
        u.role,
    )

    for row in rows:
        row["category"] = CATEGORY_BY_SCENE[row["scene"]]
        if (
            not row["session_id"]
            and row["card_ref"] in casebook.BOOK
            and row["id"] != "A-01"
        ):
            spec = casebook.BOOK[row["card_ref"]]
            row.update(title=spec.title, opening=spec.summary)
    return rows


def cards(c, u):
    rows = many(
        c,
        "SELECT ref,body->>'title' AS title,body->>'scene' scene,body->'public' AS info FROM card WHERE scope=%s AND phase='published' ORDER BY ref",
        u.scope,
    )

    for row in rows:
        row["category"] = CATEGORY_BY_SCENE[row["scene"]]
        b = casebook.BOOK.get(row["ref"])
        if b:
            row.update(
                title=b.title,
                info={"opening": b.summary, "policy": b.policy},
                variants=len(b.rows),
            )
    return rows


@router.get("/dashboard")
def dashboard(u=Depends(user)):
    with engine.connect() as c:
        return dict(
            user=dict(u),
            model=cloud.public(),
            showcase=SHOWCASE,
            coaching=coaching.catalog(),
            assignments=listing(c, u),
            categories=CATEGORIES,
            cards=cards(c, u),
            learners=many(
                c,
                "SELECT id,name FROM member WHERE scope=%s AND role='learner' AND active ORDER BY id",
                u.scope,
            )
            if u.role == "coach"
            else [],
        )


@router.get("/assignments")
def assignments(u=Depends(user)):
    with engine.connect() as c:
        return listing(c, u)


@router.get("/cards")
def available(u=Depends(coach)):
    with engine.connect() as c:
        return cards(c, u)


@router.get("/reviews")
def reviews(u=Depends(coach)):
    with engine.connect() as c:
        return [
            r
            for r in listing(c, u)
            if r["status"] == "REVIEW_PENDING" or r.get("contested")
        ]


def replay(c, request, u, kind, res, data):
    key = request.headers.get("idempotency-key", "")
    check(re.fullmatch("[a-zA-Z0-9_.:-]{1,128}", key), "KEY_REQUIRED", 400)
    fp = hashlib.sha256(
        json.dumps(data.model_dump(), sort_keys=True).encode()
    ).hexdigest()
    sql(
        c,
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        json.dumps([u.id, kind, res, key]),
    )
    old = one(
        c,
        "SELECT * FROM operation WHERE actor=%s AND kind=%s AND resource=%s AND key=%s",
        u.id,
        kind,
        res,
        key,
    )
    if old:
        check(old.fingerprint == fp, "KEY_REUSED", 409)
        return old.id, receipt(old)
    op = uid()
    sql(
        c,
        "INSERT INTO operation(id,actor,resource,kind,key,fingerprint,status,base_rev,body) VALUES(%s,%s,%s,%s,%s,%s,'pending',%s,%s)",
        op,
        u.id,
        res,
        kind,
        key,
        fp,
        getattr(data, "expected_rev", None),
        data.model_dump(),
    )
    return op, None


def receipt(op):
    return JSONResponse(
        op.receipt or dict(operation_id=op.id, status=op.status),
        202 if op.status == "pending" else 200,
    )


def finish(c, op, result, code=201):
    result["operation_id"] = op
    sql(c, "UPDATE operation SET status='done',receipt=%s WHERE id=%s", result, op)
    return JSONResponse(result, code)


class Assign(Input):
    learner_id: str
    card_ref: str
    mode: Literal["practice"] = "practice"


def member(c, u, id):
    check(
        one(
            c,
            "SELECT id FROM member WHERE id=%s AND scope=%s AND role='learner' AND active FOR UPDATE",
            id,
            u.scope,
        )
    )


@router.post("/assignments")
def assign(data: Assign, request: Request, u=Depends(coach)):
    with engine.begin() as c:
        member(c, u, data.learner_id)
        op, old = replay(c, request, u, "assign", data.learner_id, data)
        if old:
            return old
        check(
            one(
                c,
                "SELECT ref FROM card WHERE scope=%s AND ref=%s AND phase='published' FOR SHARE",
                u.scope,
                data.card_ref,
            ),
            "UNAVAILABLE",
            409,
        )
        aid = uid()
        sql(
            c,
            "INSERT INTO assignment(id,scope,learner,card_ref,mode) VALUES(%s,%s,%s,%s,'practice')",
            aid,
            u.scope,
            data.learner_id,
            data.card_ref,
        )
        return finish(c, op, dict(assignment_id=aid, status="ASSIGNED"))


def access(c, u, field, id, lock=False):
    a = one(
        c,
        f"""SELECT a.*,b.phase,d.id sid FROM assignment a JOIN card b ON b.scope=a.scope AND b.ref=a.card_ref
       LEFT JOIN drill d ON d.assignment=a.id LEFT JOIN review v ON v.drill=d.id LEFT JOIN report p ON p.review=v.id
       WHERE {field}=%s AND NOT a.cancelled AND a.scope=%s AND (a.learner=%s OR %s='coach')"""
        + (" FOR SHARE OF b" if lock else ""),
        id,
        u.scope,
        u.id,
        u.role,
    )
    check(a)
    if a.mode == "shift":
        check(
            one(
                c,
                "SELECT 1 FROM reception WHERE assignment=%s AND admitted IS NOT NULL",
                a.id,
            ),
            "QUEUED",
            409,
        )
    check(a.phase != "withdrawn", "WITHDRAWN", 409)
    return a


def session_view(c, u, a):
    # One snapshot of both records, including when a second tab submits a turn.
    d = one(
        c,
        """SELECT d.*, op.body->>'text' pending_text FROM drill d
        LEFT JOIN operation op ON op.id=d.pending AND op.actor=%s
          AND op.resource=d.id AND op.kind='turn' AND op.status='pending'
          AND op.base_rev=d.rev AND d.status='ACTIVE'
        WHERE d.assignment=%s""",
        u.id,
        a.id,
    )
    turns = many(
        c, "SELECT body FROM turn WHERE drill=%s AND seq<=%s ORDER BY seq", d.id, d.rev
    )
    state = restore(d.state)
    shift = (
        one(
            c,
            "SELECT level,target,first_ms,last_ms,replies,late FROM reception WHERE assignment=%s",
            a.id,
        )
        if a.mode == "shift"
        else None
    )
    independent = (
        a.growth_stage == 3
        or a.mode == "final_exam"
        or (shift and shift.level == "hard")
    ) and (
        d.status in ("ACTIVE", "SCORING")
        or (d.status == "REVIEW_PENDING" and u.role == "learner")
    )
    desk_info = desk.desk_view(state)
    if independent and desk_info:
        # The service desk still accepts actions and returns real simulation receipts.
        # Hide the training checklist, including in the API response.
        desk_info["missing"] = ["资料未齐"] if desk_info["missing"] else []
    tip = None
    if (
        u.id == a.learner
        and d.status == "ACTIVE"
        and not d.pending
        and not independent
        and mentor.enabled(state, a)
    ):
        tip = mentor.advise(state, a.skill if a.growth_stage else None).public(
            state.no_progress_count >= 3
        )
        if a.growth_stage == 2:
            tip = dict(task=tip["task"], can_show=False, target="", brief=True)
    # Only a provisional score breakdown is visible before sign-off.
    preview = reason = None
    if d.status == "REVIEW_PENDING":
        mark = one(c, "SELECT assessment FROM review WHERE drill=%s", d.id).assessment
        reason = mark.get("routing_reason")
        preview = dict(
            scores={k: mark["items"][k]["score"] for k in DIMENSIONS},
            serious=mark["serious"],
        )
    return dict(
        session_id=d.id,
        shift=dict(shift) if shift else None,
        audit=integrity.findings(state)
        if d.status == "PUBLISHED"
        or (u.role == "coach" and d.status == "REVIEW_PENDING")
        else [],
        final_exam=a.mode == "final_exam",
        group_id=a.group_id,
        retry_turn=a.retry_turn,
        retry_report=a.retry_report,
        review_reason=reason,
        score_preview=preview,
        guidance=tip,
        growth=dict(skill=a.skill, stage=a.growth_stage) if a.growth_stage else None,
        example_views=state.example_views,
        language_turns=language.incidents(state)
        if (d.status == "REVIEW_PENDING" and u.role == "coach")
        or (d.status == "ACTIVE" and u.id == a.learner and not independent)
        else [],
        desk=desk_info,
        progress=dict(
            count=state.no_progress_count,
            paused=state.no_progress_count >= 3 and d.status == "ACTIVE",
            log=[] if independent else state.progress_log,
            pauses=state.pauses,
            bonus=state.bonus,
            hint=desk.hint(state)
            if d.status == "ACTIVE" and not a.growth_stage and not independent
            else "",
        )
        if state.assisted
        else None,
        assignment_id=a.id,
        card_ref=a.card_ref,
        source_report=a.source_report,
        title=d.state["card"].get("title"),
        # Open-book exams use the same public policy as practice, never the solution.
        policy=state.card["public"]["policy"],
        opening=d.state.get("opening") or d.state["card"]["public"]["opening"],
        varied="variant" in d.state["card"],
        guided=d.state["card"].get("guided", False),
        persona=d.state.get("persona"),
        persona_name=customer.PERSONAS[d.state["persona"]][0]
        if d.state.get("persona")
        else None,
        intensity=d.state.get("intensity", "standard"),
        opening_usage=d.state.get("opening_usage", []),
        reactions=d.state.get("reactions", [])
        if d.status == "PUBLISHED"
        or (d.status == "REVIEW_PENDING" and u.role == "coach")
        else [],
        max_turns=state.max_turns,
        rev=d.rev,
        status=d.status,
        reason=d.reason,
        trace=[
            dict(
                action=t["body"]["action"],
                nodes=t["body"]["nodes"],
                rationale=t["body"].get("rationale"),
                events=[
                    dict(id=e.id, kind=e.kind, ref=e.ref_event_id, excerpt=excerpt(e))
                    for e in state.events if e.turn == t["body"]["turn"]
                ],
            )
            for t in turns
        ]
        if d.status == "PUBLISHED"
        or (d.status == "REVIEW_PENDING" and u.role == "coach")
        else [],
        pending=d.pending if u.id == a.learner else None,
        pending_text=d.pending_text if u.id == a.learner else None,
        history=[
            {k: t["body"][k] for k in ("turn", "text", "reply", "usage")} for t in turns
        ],
    )


class Encounter(Input):
    practical: bool = False
    persona: Literal["random", "direct", "hurried", "careful", "warm"] = "random"
    intensity: Literal["standard", "challenge"] = "standard"


# Avoid duplicate calls from two tabs in this local single-server deployment.
opening_locks = [threading.Lock() for _ in range(64)]


@router.post("/assignments/{id}/session")
def start(id: str, data: Encounter = Encounter(), u=Depends(learner)):
    with engine.connect() as c:
        assigned = access(c, u, "a.id", id)
        cohorts.can_exam(c, u, assigned)
    # Two different assignments for the same learner and family share a draw lock.
    with opening_locks[hash((u.scope, u.id, assigned.card_ref)) % len(opening_locks)]:
        with engine.connect() as c:
            a = access(c, u, "a.id", id)
            if a.sid:
                return JSONResponse(session_view(c, u, a), 200)
            card = one(
                c,
                "SELECT body FROM card WHERE scope=%s AND ref=%s",
                a.scope,
                a.card_ref,
            ).body
            recent = many(
                c,
                """SELECT d.state->>'opening' AS first_line FROM drill d
                JOIN assignment a ON d.assignment=a.id
                WHERE a.scope=%s AND a.learner=%s AND a.card_ref=%s AND a.mode<>'retry'
                AND d.state->>'opening' IS NOT NULL ORDER BY a.created DESC LIMIT 3""",
                a.scope,
                a.learner,
                a.card_ref,
            )
            if a.card_ref in casebook.BOOK and a.id != "A-01":
                played = many(
                    c,
                    """SELECT (d.state->'card'->>'variant')::int AS idx,
                     d.state->'card'->'hidden' AS facts, d.state->'card'->'public'->>'opening' as request
                     FROM drill d JOIN assignment t ON t.id=d.assignment
                     WHERE t.scope=%s AND t.learner=%s AND t.card_ref=%s AND t.mode<>'retry'
                     ORDER BY d.created,d.id""",
                    a.scope,
                    a.learner,
                    a.card_ref,
                )
                history = [p["idx"] for p in played if p["idx"] is not None]
                guided = (
                    a.mode == "retrain"
                    and a.card_ref == "L-18@1"
                    and not played
                    and a.skill == "promise_boundary"
                )
                idx = 0 if guided else casebook.choose(a.card_ref, history)
                used = {
                    int(n)
                    for p in played
                    for v in (p["facts"] or {}).values()
                    for n in re.findall(r"\d{4,}", v)
                }
                serial = 10000 + secrets.randbelow(90000)
                while serial in used:
                    serial += 1
                card = casebook.instantiate(card, idx, serial)
                casebook.mix_request(card, played)
                if guided:
                    card.update(guided=True, max_turns=6)
        # The opening sees only public information. Never keep a DB lock during inference.
        s, _, payload = start_session(card, scope=a.scope)
        if a.growth_stage:
            # A client cannot turn an assessment into an easier practice session.
            data = Encounter(
                practical=growth.practical(a.skill),
                intensity="challenge" if a.growth_stage == 3 else "standard",
            )
        if a.mode in ("cohort", "final_exam"):
            data = Encounter(
                intensity="challenge" if a.mode == "final_exam" else "standard"
            )
        s = customer.setup(s, data.persona, data.intensity)
        s.assisted = True
        s.practical = data.practical and "variant" in card
        run = cloud.Run(cloud.config())
        ctx = customer.visible_context(s, payload, "", "opening")
        with obs.observe(u.scope, s.session_id, "OPEN", 0):
            s.opening, _ = run.buyer(
                payload,
                card["public"]["opening"],
                tone="opening",
                context=ctx,
                leak=lambda line: customer.private_leak(s, line, []),
                previous=[row["first_line"] for row in recent],
            )
        s.opening_usage = run.usage
        with engine.begin() as c:
            a = access(c, u, "a.id", id, True)
            check(
                one(
                    c,
                    "SELECT id FROM member WHERE active AND id=%s AND scope=%s",
                    u.id,
                    u.scope,
                ),
                "LOGIN",
                401,
            )
            check(
                one(
                    c,
                    "SELECT id FROM assignment WHERE id=%s AND NOT cancelled FOR UPDATE",
                    a.id,
                ),
                "STALE_PLAN",
                409,
            )
            cohorts.can_exam(c, u, a)
            exists = one(c, "SELECT id FROM drill WHERE assignment=%s", a.id)
            if not exists:
                sql(
                    c,
                    "INSERT INTO drill(id,assignment,state) VALUES(%s,%s,%s)",
                    s.session_id,
                    a.id,
                    asdict(s),
                )
            return JSONResponse(session_view(c, u, a), 200 if exists else 201)


@router.get("/sessions/{id}")
def get_session(id: str, u=Depends(user)):
    with engine.connect() as c:
        return session_view(c, u, access(c, u, "d.id", id))


class Version(Input):
    expected_rev: int = Field(ge=0)


class DeskAction(Version):
    action: Literal[
        "lookup",
        "logistics",
        "submit",
        "follow",
        "escalate",
        "receive",
        "feedback",
        "resume",
        "finish",
        "example",
    ]
    expected_steps: int = Field(ge=0)
    identifier: str = Field(default="", max_length=140)
    choice: str = Field(default="", max_length=60)
    channel: str = Field(default="", max_length=30)


class Turn(Version):
    text: str = Field(min_length=1, max_length=1000)


class DraftCheck(Turn):
    expected_steps: int = Field(ge=0)


@router.post("/sessions/{id}/draft-check")
def draft_check(id: str, data: DraftCheck, u=Depends(learner)):
    """Read only the current practice snapshot. Never enqueue or record a draft."""
    text = data.text.strip()
    check(text and chr(0) not in text, "INVALID_INPUT", 422)
    with engine.connect() as c:
        a = access(c, u, "d.id", id, True)
        check(a.mode == "self" and not a.growth_stage, "NO_EXAMPLE", 409)
        d = one(c, "SELECT * FROM drill WHERE id=%s FOR SHARE", id)
        check(d.status == "ACTIVE", "CLOSED", 409)
        check(not d.pending, "TURN_PENDING", 409)
        state = restore(d.state)
        check(state.practical and mentor.enabled(state, a), "NO_EXAMPLE", 409)
        check(state.no_progress_count < 3, "PAUSED", 409)
        check(
            d.rev == data.expected_rev
            and len(state.operations) + len(state.pauses) == data.expected_steps,
            "STALE_REV",
            409,
        )
        # This deterministic reader never contacts the configured model.
        kinds = cloud.practice_reading(text)["kinds"]
        # Preserve leading spaces in the offsets returned to the editor.
        return integrity.draft_review(state, data.text, kinds)


def modify(id, data, request, u, kind):
    with engine.begin() as c:
        assignment = access(c, u, "d.id", id, True)
        if kind == "turn":
            check(data.text.strip() and chr(0) not in data.text, "INVALID_INPUT", 422)
        op, old = replay(c, request, u, kind, id, data)
        if old:
            return old
        d = one(c, "SELECT * FROM drill WHERE id=%s FOR UPDATE", id)
        check(d.rev == data.expected_rev, "STALE_REV", 409)
        check(d.status == "ACTIVE", "CLOSED", 409)
        check(not d.pending, "TURN_PENDING", 409)
        if kind != "exit":
            cohorts.can_exam(c, u, assignment)
        state = restore(d.state)
        paused = state.assisted and state.no_progress_count >= 3
        if kind == "desk":
            check(state.assisted, "DESK_DISABLED", 409)
            check(
                len(state.operations) + len(state.pauses) == data.expected_steps,
                "STALE_REV",
                409,
            )
            action = data.action
            if action == "example":
                check(not paused, "PAUSED", 409)
                check(
                    assignment.mode != "final_exam"
                    and (
                        assignment.mode != "shift"
                        or not one(
                            c,
                            "SELECT 1 FROM reception WHERE assignment=%s AND level='hard'",
                            assignment.id,
                        )
                    )
                    and assignment.growth_stage in (None, 1)
                    and mentor.enabled(state, assignment),
                    "NO_EXAMPLE",
                    409,
                )
                tip = mentor.advise(
                    state, assignment.skill if assignment.growth_stage else None
                )
                check(tip.sample, "NO_EXAMPLE", 409)
                view = dict(turn=state.rev + 1, step=tip.step)
                if view not in state.example_views:
                    state.example_views.append(view)
                    sql(c, "UPDATE drill SET state=%s WHERE id=%s", asdict(state), id)
                return finish(c, op, dict(text=tip.sample, turn=state.rev + 1), 200)
            if action in ("resume", "finish"):
                check(paused, "NOT_PAUSED", 409)
                state.pauses.append(dict(turn=state.rev, action=action))
                if action == "finish":
                    state.status = "ended"
                    state.end_reason = "submitted"
                    sql(
                        c,
                        "UPDATE drill SET state=%s,status='SCORING',reason='submitted' WHERE id=%s",
                        asdict(state),
                        id,
                    )
                    sql(
                        c,
                        "INSERT INTO job(id,drill,op,kind) VALUES(%s,%s,%s,'SCORE')",
                        uid(),
                        id,
                        op,
                    )
                    floor.advance(c, assignment.id, True)
                    return finish(c, op, dict(status="SCORING", rev=d.rev), 200)
                state.no_progress_count = 0
                state.bonus = 3
            else:
                check(not paused, "PAUSED", 409)
                try:
                    state = desk.run(
                        state, action, data.identifier, data.choice, data.channel
                    )
                except ValueError as exc:
                    raise HTTPException(409, str(exc))
                from app.domain.t02 import public_summary

                state.role_summary = public_summary(state)
                if action in ("submit", "receive", "feedback"):
                    floor.schedule(c, state)
            sql(c, "UPDATE drill SET state=%s WHERE id=%s", asdict(state), id)
            return finish(c, op, dict(status="ACTIVE", rev=d.rev), 200)
        if kind == "turn":
            check(not paused, "PAUSED", 409)
        if kind == "exit":
            sql(
                c, "UPDATE drill SET status='EXITED',reason='user_exit' WHERE id=%s", id
            )
            floor.advance(c, assignment.id, True)
            return finish(c, op, dict(status="EXITED", session_id=id, rev=d.rev), 200)
        if assignment.mode == "shift":
            floor.sent(c, assignment.id)
        sql(c, "UPDATE drill SET pending=%s WHERE id=%s", op, id)
        sql(
            c,
            "INSERT INTO job(id,drill,op,kind) VALUES(%s,%s,%s,'TURN')",
            uid(),
            id,
            op,
        )
        return JSONResponse(dict(operation_id=op, status="pending"), 202)


@router.post("/sessions/{id}/desk")
def desk_action(id: str, data: DeskAction, request: Request, u=Depends(learner)):
    return modify(id, data, request, u, "desk")


@router.post("/sessions/{id}/turns")
def send(id: str, data: Turn, request: Request, u=Depends(learner)):
    return modify(id, data, request, u, "turn")


@router.post("/sessions/{id}/exit")
def stop(id: str, data: Version, request: Request, u=Depends(learner)):
    return modify(id, data, request, u, "exit")


@router.get("/operations/{id}")
def operation(id: str, u=Depends(user)):
    with engine.connect() as c:
        op = one(c, "SELECT * FROM operation WHERE id=%s AND actor=%s", id, u.id)
        check(op)
        if op.kind in ("turn", "exit", "desk"):
            access(c, u, "d.id", op.resource)
        elif op.kind == "enroll":
            check(op.resource == u.scope and u.role == "coach")
        elif op.kind == "publish":
            access(c, u, "v.id", op.resource)
        elif op.kind in ("retrain", "retry", "appeal"):
            access(c, u, "p.id", op.resource)
        else:
            access(c, u, "a.id", op.receipt["assignment_id"])
        return op.receipt or dict(operation_id=id, status=op.status)


@router.get("/reviews/{id}")
def review(id: str, u=Depends(coach)):
    with engine.connect() as c:
        a = access(c, u, "v.id", id)
        v = one(
            c,
            "SELECT v.*,d.state FROM review v JOIN drill d ON d.id=v.drill WHERE v.id=%s",
            id,
        )
        ticket = one(
            c,
            """SELECT x.seq,x.reason,p.body,p.id FROM appeal x JOIN report p ON p.id=x.report
            WHERE p.review=%s AND NOT p.held AND x.decision IS NULL""",
            id,
        )
        base = ticket.body if ticket else v.assessment
        s = restore(v.state)
        return dict(
            review_id=id,
            rev=v.rev,
            assessment=base,
            appeal=dict(turn=ticket.seq, reason=ticket.reason) if ticket else None,
            notes=tutor.view(c, id, s, base, a.retry_turn or 1),
            suggested={
                x["code"]: x["evidence"]["turn"] for x in base.get("findings", [])
            }
            if ticket
            else coaching.suggest(s, base),
            events=v.state["events"],
            session=session_view(c, u, a),
        )


class Edit(Input):
    score: int
    turn: int


class Finding(Input):
    code: str
    turn: int = Field(ge=1, strict=True)


class Publish(Input):
    findings: list[Finding] = Field(default_factory=list, max_length=len(coaching.TAGS))
    expected_review_rev: int
    reason: str = Field(min_length=1, max_length=500)
    serious: bool
    edits: dict[str, Edit] = {}
    final_skills: list[str] | None = None


@router.post("/reviews/{id}/publish")
def publish(id: str, data: Publish, request: Request, u=Depends(coach)):
    with engine.begin() as c:
        a = access(c, u, "v.id", id, True)
        op, old = replay(c, request, u, "publish", id, data)
        if old:
            return old
        if a.growth_stage:
            member(c, u, a.learner)
        d = one(c, "SELECT * FROM drill WHERE id=%s FOR UPDATE", a.sid)
        v = one(c, "SELECT * FROM review WHERE id=%s FOR UPDATE", id)
        ticket = one(
            c,
            """SELECT p.id,p.body FROM appeal x JOIN report p ON p.id=x.report
          WHERE p.review=%s AND NOT p.held AND x.decision IS NULL FOR UPDATE OF x""",
            id,
        )
        check(
            (d.status == "REVIEW_PENDING" or (ticket and d.status == "PUBLISHED"))
            and v.rev == data.expected_review_rev,
            "STALE_REVIEW",
            409,
        )
        try:
            out = resolve(
                restore(d.state),
                ticket.body if ticket else v.assessment,
                data.model_dump()["edits"],
                data.serious,
                data.reason,
            )
        except ValueError as e:
            raise HTTPException(409, str(e))
        if data.final_skills is not None:
            skills = list(dict.fromkeys(data.final_skills))
            check(
                set(skills) <= set(out["skills"])
                and (skills or out["verdict"] == "pass")
                and (not data.serious or "promise_boundary" in skills),
                "INVALID_SKILL",
                409,
            )
            out["skills"] = skills
        try:
            coaching.attach(restore(d.state), out, data.findings)
        except ValueError as e:
            raise HTTPException(409, str(e))
        result = grading.save(
            c,
            a,
            d,
            id,
            v.rev,
            v.assessment,
            out,
            data.reason,
            data.model_dump()["edits"],
            u.id,
            "appeal" if ticket else "human",
            ticket.id if ticket else None,
        )
        return finish(c, op, result)


@router.get("/reports/{id}")
def report(id: str, u=Depends(user)):
    with engine.connect() as c:
        a = access(c, u, "p.id", id)
        p = one(
            c,
            "SELECT p.body,p.review,m.name FROM current_report p LEFT JOIN member m ON p.reviewer=m.id WHERE p.id=%s AND NOT held",
            id,
        )
        check(p)
        body = dict(p.body)
        if u.role != "coach":
            for key in ["initial", "edits", "event_ids"]:
                body.pop(key, None)
        s = restore(one(c, "SELECT state FROM drill WHERE id=%s", a.sid).state)
        complaint = one(
            c,
            """SELECT x.seq AS turn,x.reason,x.decision IS NULL AS pending,
                p.body->'total' AS original_total,p.body->'items' AS original_items,p.verdict AS original_verdict,
                p.body->'serious' AS original_serious,p.body->'review_type' AS original_method
                FROM appeal x JOIN report p ON p.id=x.report WHERE x.report=%s""",
            id,
        )
        return dict(
            report_id=id,
            notes=tutor.view(c, p.review, s, body, a.retry_turn or 1),
            comparison=redo.origin(c, a),
            appeal=dict(complaint) if complaint else None,
            reviewer=p.name
            or ("规则复核" if body.get("review_type") == "rules" else "AI 自动复核"),
            assessment=body,
            feedback=feedback(c, a, body),
            session=session_view(c, u, a),
            followups=many(
                c, "SELECT id,card_ref,skill FROM assignment WHERE source_report=%s", id
            ),
            needs=[
                r["skill"]
                for r in many(c, "SELECT skill FROM needs_card WHERE report=%s", id)
            ],
        )


class Retry(Input):
    turn: int = Field(ge=1, strict=True)


class Appeal(Retry):
    reason: str = Field(min_length=1, max_length=500)


@router.get("/notebook")
def notebook(u=Depends(learner)):
    with engine.connect() as c:
        return redo.notebook(c, u)


@router.post("/reports/{id}/retry")
def retry(id: str, data: Retry, request: Request, u=Depends(learner)):
    with engine.begin() as c:
        a = access(c, u, "p.id", id, True)
        member(c, u, u.id)
        op, old = replay(c, request, u, "retry", id, data)
        if old:
            return old
        check(one(c, "SELECT id FROM report WHERE id=%s AND NOT held", id))
        try:
            receipt_data, status = redo.create(c, a, id, data.turn)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return finish(c, op, receipt_data, status)


@router.post("/reports/{id}/appeal")
def file_appeal(id: str, data: Appeal, request: Request, u=Depends(learner)):
    with engine.begin() as c:
        a = access(c, u, "p.id", id, True)
        member(c, u, u.id)
        op, old = replay(c, request, u, "appeal", id, data)
        if old:
            return old
        p = one(
            c,
            """SELECT p.id,d.rev FROM report p JOIN review v ON v.id=p.review JOIN drill d ON v.drill=d.id
            WHERE p.id=%s AND NOT p.held AND d.status='PUBLISHED' FOR UPDATE OF v""",
            id,
        )
        check(p)
        check(
            data.turn <= p.rev and data.reason.strip() and chr(0) not in data.reason,
            "INVALID_INPUT",
            422,
        )
        added = sql(
            c,
            """INSERT INTO appeal(report,learner,seq,reason) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            id,
            a.learner,
            data.turn,
            data.reason.strip(),
        )
        check(added.rowcount == 1, "APPEAL_EXISTS", 409)
        return finish(c, op, dict(report_id=id, status="REVIEW_PENDING"))


@router.post("/reports/{id}/coach")
def enrich(id: str, u=Depends(user)):
    # Cache per report. Never hold a transaction open while sending to the model.
    with opening_locks[hash(id) % len(opening_locks)]:
        with engine.connect() as c:
            access(c, u, "p.id", id)
            p = one(
                c,
                """SELECT p.review,d.state,t.notes FROM report p JOIN review v ON v.id=p.review
                JOIN drill d ON v.drill=d.id LEFT JOIN tutor_advice t ON t.review=p.review
                WHERE p.id=%s AND NOT p.held AND d.status='PUBLISHED'""",
                id,
            )
            check(p)
            s = restore(p.state)
            if p.notes and len(p.notes) == s.rev:
                return dict(count=s.rev)
        run = cloud.Run(cloud.config())
        check(run.cfg, "CLOUD_REQUIRED", 409)
        with obs.observe(u.scope, s.session_id, "COACH", s.rev):
            notes = tutor.generate(s, run)
        check(notes, "ADVICE_UNAVAILABLE", 502)
        with engine.begin() as c:
            access(c, u, "p.id", id, True)
            check(one(c, "SELECT id FROM report WHERE id=%s AND NOT held", id))
            count = tutor.store(c, p.review, run.cfg.model, notes)
        return dict(count=count)


class Target(Input):
    skill: str
    card_ref: str | None = None


@router.post("/reports/{id}/retraining")
def retrain(id: str, data: Target, request: Request, u=Depends(coach)):
    with engine.begin() as c:
        a = access(c, u, "p.id", id, True)
        member(c, u, a.learner)
        op, old = replay(c, request, u, "retrain", id, data)
        if old:
            if (
                old.status_code == 200
                and one(c, "SELECT status FROM operation WHERE id=%s", op).status
                == "failed"
            ):
                old.status_code = 409
            return old
        p = one(
            c,
            "SELECT body FROM current_report WHERE id=%s AND NOT held AND verdict='retrain'",
            id,
        )
        check(p and data.skill in p.body["skills"], "INVALID_SKILL", 409)
        exists = one(
            c,
            "SELECT id FROM assignment WHERE source_report=%s AND skill=%s",
            id,
            data.skill,
        )
        if exists:
            aid = exists.id
        else:
            choices = many(
                c,
                """SELECT b.ref FROM card b JOIN card src ON src.ref=%s AND src.scope=b.scope
              WHERE b.scope=%s AND b.phase='published' AND (b.body->>'skill'=%s OR b.body->>'secondary'=%s)
              AND abs((b.body->>'difficulty')::int-(src.body->>'difficulty')::int)<=1
              AND NOT EXISTS(SELECT 1 FROM assignment x JOIN card t ON t.ref=x.card_ref AND t.scope=x.scope
              WHERE x.learner=%s AND t.body->>'family'=b.body->>'family') ORDER BY CASE WHEN b.ref='L-18@1' THEN 0 WHEN b.body->>'skill'=%s THEN 1 ELSE 2 END,b.ref FOR SHARE OF b""",
                a.card_ref,
                u.scope,
                data.skill,
                data.skill,
                a.learner,
                data.skill,
            )
            if not choices:
                sql(
                    c,
                    "INSERT INTO needs_card VALUES(%s,%s) ON CONFLICT DO NOTHING",
                    id,
                    data.skill,
                )
                err = dict(detail="NO_CARD", operation_id=op)
                sql(
                    c,
                    "UPDATE operation SET status='failed',receipt=%s WHERE id=%s",
                    err,
                    op,
                )
                return JSONResponse(err, 409)
            ref = data.card_ref or choices[0]["ref"]
            check(any(b["ref"] == ref for b in choices), "INVALID_CARD", 409)
            aid = uid()
            sql(
                c,
                "INSERT INTO assignment(id,scope,learner,card_ref,mode,source_report,skill) VALUES(%s,%s,%s,%s,'retrain',%s,%s)",
                aid,
                u.scope,
                a.learner,
                ref,
                id,
                data.skill,
            )
            sql(
                c, "DELETE FROM needs_card WHERE report=%s AND skill=%s", id, data.skill
            )
        return finish(
            c,
            op,
            dict(
                assignment_id=aid,
                source_report_id=id,
                mode="retrain",
                status="ASSIGNED",
            ),
            200 if exists else 201,
        )


def growth_learner(c, u, requested):
    target = requested or u.id
    check(u.role == "coach" or target == u.id, "FORBIDDEN", 403)
    record = one(
        c,
        "SELECT id,name FROM member WHERE scope=%s AND id=%s AND active AND role='learner'",
        u.scope,
        target,
    )
    check(record)
    return dict(record)


@router.get("/growth")
def learning_path(learner_id: str | None = None, u=Depends(user)):
    with engine.connect() as c:
        member_info = growth_learner(c, u, learner_id)
        view, _ = growth.plan(c, u.scope, member_info["id"])
        return dict(view, learner=member_info)


class Enrol(Input):
    learner_id: str
    version: str = Field(min_length=1, max_length=64)


@router.post("/growth/start")
def enrol(data: Enrol, request: Request, u=Depends(user)):
    with engine.begin() as c:
        target = growth_learner(c, u, data.learner_id)["id"]
        member(c, u, target)
        op, old = replay(c, request, u, "growth", target, data)
        if old:
            access(c, u, "a.id", json.loads(old.body)["assignment_id"])
            return old
        view, meta = growth.plan(c, u.scope, target)
        step = view["plan"]
        if step["assignment_id"]:
            return finish(c, op, dict(assignment_id=step["assignment_id"]), 200)
        check(step["version"] == data.version, "STALE_PLAN", 409)
        aid = growth.schedule(c, u.scope, target, view, meta)
        check(aid, "NO_GROWTH_CARD", 409)
        return finish(c, op, dict(assignment_id=aid))


class Practice(Input):
    card_ref: str


@router.post("/practice")
def practice(data: Practice, request: Request, u=Depends(learner)):
    with engine.begin() as c:
        member(c, u, u.id)
        check(
            one(
                c,
                "SELECT ref FROM card WHERE scope=%s AND ref=%s AND phase='published' FOR SHARE",
                u.scope,
                data.card_ref,
            ),
            "UNAVAILABLE",
            409,
        )
        op, old = replay(c, request, u, "practice", data.card_ref, data)
        if old:
            return old
        aid, code = pick(c, u, data.card_ref)
        return finish(c, op, dict(assignment_id=aid), code)


class Shift(Input):
    level: Literal["auto", "easy", "normal", "hard"] = "auto"


@router.get("/floor")
def reception(compact: bool = False, u=Depends(learner)):
    with engine.connect() as c:
        return dict(
            rows=floor.board(c, u),
            recommend=None if compact else floor.profile(c, u)[0],
        )


@router.post("/floor")
def begin_shift(data: Shift, request: Request, u=Depends(learner)):
    with opening_locks[hash((u.scope, u.id, "floor")) % len(opening_locks)]:
        # Preflight transaction rolls back its placeholder. No lock during inference.
        with engine.connect() as c:
            _, old = replay(c, request, u, "shift", "floor", data)
            if old:
                return old
            check(
                not any(r["status"] in ("ACTIVE", "QUEUED") for r in floor.board(c, u)),
                "SHIFT_ACTIVE",
                409,
            )
            args = floor.prepare(c, u, data.level)
            check(len(args[0]) >= 3, "UNAVAILABLE", 409)
        rows = floor.build(u, *args)
        with engine.begin() as c:
            member(c, u, u.id)
            op, old = replay(c, request, u, "shift", "floor", data)
            if old:
                return old
            check(
                not any(r["status"] in ("ACTIVE", "QUEUED") for r in floor.board(c, u)),
                "SHIFT_ACTIVE",
                409,
            )
            for ref in sorted(r[1] for r in rows):
                check(
                    one(
                        c,
                        "SELECT ref FROM card WHERE scope=%s AND ref=%s AND phase='published' FOR SHARE",
                        u.scope,
                        ref,
                    ),
                    "UNAVAILABLE",
                    409,
                )
            floor.insert(c, u, rows)
            return finish(c, op, dict(batch=rows[0][3]))


from app.services import studio, quality_api

obs.register(router, coach)
cohorts.register(router, user, coach, replay, finish)
quality_api.register(router, coach)
studio.register(router, coach)
app.include_router(router)
