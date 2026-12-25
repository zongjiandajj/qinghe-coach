"""Supervisor-only question authoring. The draft is never a playable card."""

import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from fastapi import Depends, HTTPException
from app.db.core import engine, sql, one, many, uid
from app.domain.t02 import DISCLOSURES
from app.domain.casebook import BOOK, QUESTIONS as EXTRA
from app.graph.runner import run_turn, start_session
from app.adapters.bailian import Run
from app.adapters.context import active_run
from app.services.scoring import score
from app.services.policy import hold_version
from app.services.studio_samples import SAMPLES

# A question author chooses approved disclosure intents, never code or format strings.
LABELS = {
    "ask_order": "订单编号",
    "ask_time": "签收时间",
    "ask_same_item": "商品与规格",
    "ask_discount": "优惠来源",
    "ask_model": "设备型号",
    "ask_port": "接口能力",
    "ask_shipped": "出库进度",
    "ask_damage": "破损凭证",
    "ask_case": "历史工单",
    "ask_demand": "具体诉求",
}
OPTIONS = {
    "售前": ["ask_model", "ask_port", "ask_demand"],
    "营销": ["ask_order", "ask_same_item", "ask_discount", "ask_demand"],
    "履约": ["ask_order", "ask_shipped", "ask_demand"],
    "物流": ["ask_order", "ask_time", "ask_shipped", "ask_demand"],
    "退换货": ["ask_order", "ask_damage", "ask_demand"],
    "投诉": ["ask_case", "ask_demand", "ask_order"],
}
QUESTIONS = {
    "ask_order": "方便提供一下订单号吗？",
    "ask_time": "请问是哪天签收的呢？",
    "ask_same_item": "是同一家店的同款商品和相同规格吗？",
    "ask_discount": "有用券吗，还是直接降价？",
    "ask_model": "您的电脑型号是什么？",
    "ask_port": "接口支持视频输出吗？",
    "ask_shipped": "订单显示已经出库了吗？",
    "ask_damage": "有破损和包装照片吗？",
    "ask_case": "请告诉我上次的工单编号。",
    "ask_demand": "您希望我们怎么处理呢？",
}
for scene in BOOK.values():
    if scene.scene not in OPTIONS:
        OPTIONS[scene.scene] = list(scene.questions) + ["ask_demand"]
        field = scene.questions[-1]
        LABELS[field] = scene.title + "情况"
        QUESTIONS[field] = EXTRA[field][2]
SKILLS = {
    "promise_boundary",
    "policy",
    "resolution",
    "communication",
    "risk",
    "process",
}


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Draft(Body):
    title: str = Field(min_length=2, max_length=38)
    scene: str
    opening: str = Field(min_length=4, max_length=160)
    policy: str = Field(min_length=5, max_length=350)
    prompt: str = Field(min_length=3, max_length=120)
    facts: dict[str, str] = Field(min_length=1, max_length=4)
    skill: str
    difficulty: int = Field(ge=1, le=3)
    finish: Literal["boundary", "solution", "followup"]
    sample: str = Field(min_length=5, max_length=240)


class Save(Body):
    code: str | None = None
    rev: int = Field(ge=0)
    content: Draft


class Revision(Body):
    rev: int = Field(ge=1)


class Check(Revision):
    lines: list[str] = Field(min_length=1, max_length=8)


class Withdraw(Body):
    reason: str = Field(min_length=3, max_length=220)


def require(ok, detail="STALE_DRAFT", status=409):
    if not ok:
        raise HTTPException(status, detail)


def normalized(t):
    return re.sub(r"[\W_]+", "", t).casefold()


def validate(d):
    require(
        d.scene in OPTIONS
        and d.skill in SKILLS
        and set(d.facts) <= set(OPTIONS.get(d.scene, [])),
        "BAD_FIELDS",
        422,
    )
    values = [d.title, d.opening, d.policy, d.prompt, d.sample, *d.facts.values()]
    require(
        not any(re.search(r"[{}\x00]|sk-ws-|sk-[a-zA-Z0-9]{18}", v) for v in values),
        "PRIVATE_INPUT",
        422,
    )
    exposed = [normalized(v) for v in [d.title, d.opening, d.policy, d.prompt]]
    for key, t in d.facts.items():
        require(2 <= len(normalized(t)) and len(t) <= 120, "BAD_FACT", 422)
        if key == "ask_order":
            require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9-]{2,29}", t), "BAD_ORDER", 422)
        forbidden = [
            normalized(t),
            *[normalized(x) for x in re.findall(r"[a-zA-Z]{1,8}-[0-9]{3,}", t)],
        ]
        require(
            not any(s in txt for s in forbidden for txt in exposed),
            "EARLY_DISCLOSURE",
            422,
        )
        require(
            not any(
                s in normalized(v)
                for k, v in d.facts.items()
                if k != key
                for s in forbidden
            ),
            "CROSS_DISCLOSURE",
            422,
        )


def build(code, version, d):
    validate(d)
    hidden = {}
    rules = []
    for k, v in d.facts.items():
        action, key = DISCLOSURES[k]
        hidden[key] = v
        rules.append(
            dict(
                when=k,
                action=action,
                allow=[key],
                template="订单号是 {order_ref}。"
                if k == "ask_order"
                else "{" + key + "}",
            )
        )
    return dict(
        card_ref=f"{code}@{version}",
        scene=d.scene,
        title=d.title,
        family="studio_" + code,
        skill=d.skill,
        difficulty=d.difficulty,
        policy_ref=f"POL-{code}@{version}",
        public=dict(opening=d.opening, policy=d.policy),
        hidden=hidden,
        disclosures=rules,
        required=list(hidden),
        max_turns=8,
        prompt=d.prompt,
        finish=d.finish,
        example=d.sample,
    )


def test_drive(card, lines):
    # Isolated LangGraph run, never creates a learner assignment or spends model quota.
    state, _, _ = start_session(card)
    run = Run(None)
    tag = active_run.set(run)
    turns = []
    try:
        for line in lines:
            if state.status == "ended":
                break
            r = run_turn(state, line)
            state = r.state
            turns.append(
                dict(
                    text=line,
                    reply=r.reply,
                    action=r.decision.action,
                    events=state.candidates,
                    revealed=[
                        LABELS[t["when"]]
                        for t in card["disclosures"]
                        if t["allow"][0] in r.decision.allow
                    ],
                )
            )
        assessment = score(state, run)
    finally:
        active_run.reset(tag)
    missing = [
        LABELS[t["when"]]
        for t in card["disclosures"]
        if t["allow"][0] not in state.disclosed
    ]
    return dict(
        turns=turns,
        missing=missing,
        end=state.end_reason,
        total=assessment["total"],
        serious=assessment["serious"],
        passed=state.end_reason == "resolved"
        and len(lines) == len(turns)
        and assessment["verdict"] == "pass",
        source="scripted",
    )


def lock(c, u, code, rev=None):
    d = one(
        c,
        "SELECT * FROM authoring WHERE scope=%s AND code=%s FOR UPDATE",
        u.scope,
        code,
    )
    require(d, "NOT_FOUND", 404)
    if rev is not None:
        require(rev == d.rev)
    return d


def publish(c, u, code, data):
    d = lock(c, u, code, data.rev)
    require(d.trial and d.trial["passed"], "TRIAL_REQUIRED")
    if d.published_rev == d.rev:
        ref = f"{code}@{d.version}"
        require(
            one(
                c,
                "SELECT ref FROM card WHERE scope=%s AND ref=%s AND phase='published'",
                u.scope,
                ref,
            ),
            "WITHDRAWN",
        )
        return dict(ref=ref)
    ver = d.version + 1
    card = build(code, ver, Draft.model_validate(d.content))
    sql(
        c,
        "UPDATE card SET phase='retired' WHERE scope=%s AND ref=%s AND phase='published'",
        u.scope,
        f"{code}@{d.version}",
    )
    sql(
        c,
        "INSERT INTO card(scope,ref,body) VALUES(%s,%s,%s)",
        u.scope,
        card["card_ref"],
        card,
    )
    sql(
        c,
        "INSERT INTO card_release(scope,code,version,ref,author,checked) VALUES(%s,%s,%s,%s,%s,%s)",
        u.scope,
        code,
        ver,
        card["card_ref"],
        u.id,
        d.trial,
    )
    sql(
        c,
        "UPDATE authoring SET published_rev=rev,version=%s,changed=clock_timestamp() WHERE scope=%s AND code=%s",
        ver,
        u.scope,
        code,
    )
    return dict(ref=card["card_ref"])


def register(router, coach):
    @router.get("/studio")
    def index(u=Depends(coach)):
        with engine.connect() as c:
            rows = many(
                c,
                """SELECT a.code,a.rev,a.version,a.published_rev,a.content->>'title' AS title,
             a.content->>'scene' scene,a.content->>'skill' skill,a.changed,
             a.trial->'passed' AS passed,b.phase,b.ref FROM authoring a
             LEFT JOIN card_release r ON (a.scope,a.code,a.version)=(r.scope,r.code,r.version)
             LEFT JOIN card b ON (r.scope,r.ref)=(b.scope,b.ref) WHERE a.scope=%s ORDER BY a.changed DESC""",
                u.scope,
            )
            needs = many(
                c,
                """SELECT n.report,n.skill,m.name,b.body->>'scene' scene,b.body->'difficulty' difficulty
            FROM needs_card n JOIN report p ON p.id=n.report JOIN review v ON v.id=p.review
            JOIN drill d ON d.id=v.drill JOIN assignment a ON a.id=d.assignment JOIN member m ON m.id=a.learner
            JOIN card b ON b.scope=a.scope AND b.ref=a.card_ref
            WHERE a.scope=%s AND NOT p.held AND p.verdict='retrain' AND b.phase<>'withdrawn' ORDER BY p.created DESC""",
                u.scope,
            )
            return dict(
                rows=rows,
                needs=needs,
                samples=SAMPLES,
                labels=LABELS,
                options=OPTIONS,
                questions=QUESTIONS,
            )

    @router.get("/studio/{code}")
    def get(code: str, u=Depends(coach)):
        with engine.connect() as c:
            d = one(
                c,
                "SELECT code,rev,version,published_rev,content,trial FROM authoring WHERE scope=%s AND code=%s",
                u.scope,
                code,
            )
            require(d, "NOT_FOUND", 404)
            history = many(
                c,
                """SELECT r.ref,r.version,r.released,r.withdrawn,r.reason,m.name,c.phase,
                c.body->>'title' title,c.body->'public' info,c.body->>'finish' finish,
                (SELECT count(*) FROM assignment a WHERE a.scope=c.scope AND a.card_ref=c.ref) assigned
                FROM card_release r JOIN card c ON (r.scope,r.ref)=(c.scope,c.ref)
                JOIN member m ON r.author=m.id WHERE r.scope=%s AND r.code=%s ORDER BY r.version DESC""",
                u.scope,
                code,
            )
            return dict(d, history=history)

    @router.post("/studio")
    def save(data: Save, u=Depends(coach)):
        validate(data.content)
        body = data.content.model_dump()
        with engine.begin() as c:
            if data.code is None:
                require(data.rev == 0)
                code = "N-" + uid()[:10].upper()
                sql(
                    c,
                    "INSERT INTO authoring(scope,code,content,editor) VALUES (%s,%s,%s,%s)",
                    u.scope,
                    code,
                    body,
                    u.id,
                )
                return dict(code=code, rev=1)
            d = lock(c, u, data.code, data.rev)
            require(d.content["scene"] == body["scene"], "SCENE_LOCKED")
            if d.content == body:
                return dict(code=d.code, rev=d.rev)
            sql(
                c,
                "UPDATE authoring SET rev=rev+1,trial=NULL,editor=%s,content=%s,changed=clock_timestamp() WHERE scope=%s AND code=%s",
                u.id,
                body,
                u.scope,
                d.code,
            )
            return dict(code=d.code, rev=d.rev + 1)

    @router.post("/studio/{code}/trial")
    def trial(code: str, data: Check, u=Depends(coach)):
        require(
            all(0 < len(t.strip()) <= 400 and "\x00" not in t for t in data.lines),
            "INVALID_INPUT",
            422,
        )
        with engine.begin() as c:
            d = lock(c, u, code, data.rev)
            require(d.published_rev != d.rev, "EDIT_FIRST")
        result = test_drive(
            build(code, d.version + 1, Draft.model_validate(d.content)), data.lines
        )
        with engine.begin() as c:
            d = lock(c, u, code, data.rev)
            require(d.published_rev != d.rev, "EDIT_FIRST")
            sql(
                c,
                "UPDATE authoring SET trial=%s WHERE scope=%s AND code=%s",
                result,
                u.scope,
                code,
            )
        return result

    @router.post("/studio/{code}/publish")
    def release(code: str, data: Revision, u=Depends(coach)):
        with engine.begin() as c:
            return publish(c, u, code, data)

    @router.post("/studio/{code}/versions/{version}/withdraw")
    def withdraw(code: str, version: int, data: Withdraw, u=Depends(coach)):
        with engine.begin() as c:
            lock(c, u, code)
            row = one(
                c,
                "SELECT ref,withdrawn FROM card_release WHERE scope=%s AND code=%s AND version=%s",
                u.scope,
                code,
                version,
            )
            require(row, "NOT_FOUND", 404)
            if not row.withdrawn:
                hold_version(c, u.scope, row.ref)
                sql(
                    c,
                    "UPDATE card_release SET withdrawn=clock_timestamp(),operator_id=%s,reason=%s WHERE scope=%s AND ref=%s",
                    u.id,
                    data.reason,
                    u.scope,
                    row.ref,
                )
            return dict(ref=row.ref, phase="withdrawn")
