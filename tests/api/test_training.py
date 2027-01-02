import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import pytest
from fastapi.testclient import TestClient
from app.db import core
from app.main import app
from app import worker
from app.services.policy import retire, withdraw
from app.adapters import bailian
from app.services.scoring import restore, score, resolve
from app.db.core import engine, sql, one, uid

X = json.loads((core.ROOT / "examples/pilot.json").read_text())
A, B = [[r["text"] for r in t["turns"]] for t in X["traces"]]


@pytest.fixture(scope="module", autouse=True)
def db():
    assert "test-" in core.HOME.name and not core.DATA.exists(), (
        "Use python -m scripts.test_all"
    )
    core.cluster()
    try:
        core.migrate()
        yield
    finally:
        core.cluster(False)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    with engine.begin() as c:
        sql(c, "TRUNCATE member,card,observation CASCADE")
    core.seed()


def client(id="U-01"):
    t = TestClient(app, base_url="http://127.0.0.1/api/v1/")
    if id == "U-09":
        key = uid()
        with engine.begin() as c:
            sql(c, "INSERT INTO login(token,actor) VALUES (%s,%s)", key, id)
        t.cookies.set("qh", key)
    else:
        assert t.post("login", json={"actor": id}).status_code == 200
    return t


def post(c, path, data={}, key=None, code=None):
    r = c.post(path, json=data, headers={"Idempotency-Key": key or uid()})
    assert r.status_code in ([code] if code else [200, 201, 202]), r.text
    return r.json()


def start(c, aid="A-01"):
    return post(c, "assignments/" + aid + "/session")["session_id"]


def send(c, s, n, text, key=None, code=202):
    return post(c, f"sessions/{s}/turns", dict(expected_rev=n, text=text), key, code)


def play(c, s, lines):
    for i, line in enumerate(lines):
        send(c, s, i, line)
        assert worker.once()
        assert c.get("sessions/" + s).json()["rev"] == i + 1


def complete(c, lines=A, aid="A-01"):
    s = start(c, aid)
    play(c, s, lines)
    assert worker.once()
    return s, client("U-02").get("reviews").json()[0]["review_id"]


def approve(v, serious=True, edits={}):
    return post(
        client("U-02"),
        "reviews/" + v + "/publish",
        dict(expected_review_rev=0, serious=serious, reason="逐轮核实", edits=edits),
    )["report_id"]


def test_c11_12_13():
    c = client()
    s = start(c)
    play(c, s, A[:2])
    call = lambda: send(c, s, 2, A[2], "K3")
    op = call()
    assert op == call()
    assert send(c, s, 2, "changed", "K3", 409)["detail"] == "KEY_REUSED"
    assert send(c, s, 1, A[2], "K3", 409)["detail"] == "KEY_REUSED"
    assert send(c, s, 2, A[2], "K4", 409)["detail"] == "TURN_PENDING"
    worker.once()
    assert send(c, s, 2, A[2], "K3", 200)["rev"] == 3
    assert send(c, s, 2, A[2], "K4", 409)["detail"] == "STALE_REV"
    with engine.connect() as db:
        for table, pred in [
            ("turn", "seq=3"),
            ("event", "seq=3"),
            ("job", "op='%s'" % op["operation_id"]),
        ]:
            assert one(db, f"SELECT count(*) AS n FROM {table} WHERE {pred}").n == 1


def test_c14(monkeypatch):
    c = client()
    s = start(c)
    play(c, s, A[:2])
    send(c, s, 2, A[2])
    a = worker.claim()
    output = worker.compute(a)
    with engine.begin() as db:
        sql(db, "UPDATE job SET expires=now()-interval '1 second' WHERE id=%s", a["id"])
    b = worker.claim()
    assert not worker.finalize(a, output)

    def broken(db, q, *args):
        if "INSERT INTO event" in q:
            raise RuntimeError()
        return sql(db, q, *args)

    with monkeypatch.context() as m:
        m.setattr(worker, "sql", broken)
        with pytest.raises(RuntimeError):
            worker.finalize(b, output)
    with engine.connect() as db:
        assert one(db, "SELECT count(*) n FROM turn").n == 2
    worker.recover(b)
    engine.dispose()
    assert worker.once() and not worker.once()
    assert c.get("sessions/" + s).json()["rev"] == 3


def test_c15():
    c = client()
    s, v = complete(c)
    p = approve(v)
    with engine.connect() as db:
        op = one(db, "SELECT * FROM operation WHERE base_rev=2")
    for other in [client("U-03"), client("U-09")]:
        for path in [
            "sessions/" + s,
            "operations/" + op.id,
            "reviews/" + v,
            "reports/" + p,
        ]:
            r = other.get(path)
            assert r.status_code in (403, 404) and A[2] not in r.text
        assert other.get("assignments").json() == []
        assert other.post(
            "sessions/" + s + "/turns",
            json=op.body,
            headers={"Idempotency-Key": op.key},
        ).status_code in (403, 404)
    assert c.get("reviews/" + v).status_code == 403
    with engine.begin() as db:
        sql(db, "UPDATE member SET active=false WHERE id='U-01'")
    assert c.get("operations/" + op.id).status_code == 401


def test_c16_17():
    c = client()
    s, v = complete(c)
    with engine.begin() as db:
        state = restore(one(db, "SELECT state FROM drill").state)
    run = bailian.Run(None)
    out = score(state, run)
    assert (out["total"], out["verdict"], out["serious"]) == (55, "retrain", True)
    res = resolve(
        state,
        out,
        {k: dict(score=20, turn=1) for k in out["items"] if k != "risk"},
        True,
        "人工调整",
    )
    assert res["total"] == 80 and res["verdict"] == "retrain"
    for bad in [
        replace(state, history=state.history[:-1]),
        *[
            replace(state, events=[e] + state.events[1:])
            for e in [
                replace(state.events[0], speaker="buyer"),
                replace(state.events[0], start=3),
            ]
        ],
    ]:
        marks = score(bad, run)
        assert marks["total"] is None
        with engine.begin() as db:
            sql(db, "UPDATE review SET assessment=%s", marks)
        assert (
            post(
                client("U-02"),
                "reviews/" + v + "/publish",
                dict(expected_review_rev=0, serious=True, reason="复核"),
                code=409,
            )["detail"]
            == "EVIDENCE_MISSING"
        )


def test_c18_24():
    c = client()
    b = client("U-02")
    quote = X["alternatives"][1]
    s, v = complete(c, A[:2] + [quote["text"], quote["next"]["text"]])
    with engine.begin() as db:
        orig = one(db, "SELECT assessment FROM review").assessment
        orig["serious"] = True
        orig["items"]["risk"]["score"] = 0
        sql(db, "UPDATE review SET assessment=%s", orig)
    p = post(
        b,
        "reviews/" + v + "/publish",
        dict(
            expected_review_rev=0,
            serious=False,
            edits={
                "risk": dict(score=20, turn=3),
                "communication": dict(score=0, turn=4),
            },
            reason="转述他人",
            final_skills=["communication"],
        ),
    )["report_id"]
    r = b.get("reports/" + p).json()["assessment"]
    assert r["initial"]["serious"] and not r["serious"]
    path = "reports/" + p + "/retraining"
    assert (
        post(b, path, dict(skill="promise_boundary"), code=409)["detail"]
        == "INVALID_SKILL"
    )
    exhaust_communication_cards()
    target = dict(skill="communication")
    for i in range(2):
        assert post(b, path, target, code=409)["detail"] == "NO_CARD"
    with engine.begin() as db:
        assert one(db, "SELECT count(*) n FROM needs_card").n == 1
        card = dict(X["cards"][1], card_ref="L-19@1", skill="communication")
        sql(
            db,
            "INSERT INTO card(scope,ref,body) VALUES ('DEMO/QH/01','L-19@1',%s)",
            card,
        )
    assert (
        post(b, path, target)["assignment_id"] == post(b, path, target)["assignment_id"]
    )
    assert not b.get("reports/" + p).json()["needs"]


def test_c19():
    c = client()
    s, v = complete(c)
    client("U-02")

    def sign(i):
        return client("U-02").post(
            "reviews/" + v + "/publish",
            json=dict(expected_review_rev=0, serious=True, reason="R3保证"),
            headers={"Idempotency-Key": str(i)},
        )

    with ThreadPoolExecutor(2) as pool:
        rs = list(pool.map(sign, range(2)))
    assert sorted(r.status_code for r in rs) == [201, 409]
    p = next(r.json()["report_id"] for r in rs if r.status_code == 201)

    def again(i):
        return post(
            client("U-02"),
            "reports/" + p + "/retraining",
            dict(skill="promise_boundary"),
        )["assignment_id"]

    with ThreadPoolExecutor(2) as pool:
        a1, a2 = pool.map(again, range(2))
    assert a1 == a2
    s2, v2 = complete(c, B, a1)
    p2 = approve(v2, False)
    assert c.get("reports/" + p2).json()["assessment"]["total"] == 100
    assert c.get("sessions/" + s2).json()["source_report"] == p
    assert [h["text"] for h in c.get("sessions/" + s).json()["history"]] == A


def test_c21_23():
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda i: start(client()), range(2))
    c = client()
    assert a == b == start(c)
    assert "T-2048" not in c.get("sessions/" + a).text
    send(c, a, 0, A[0])
    assert (
        post(c, "sessions/" + a + "/exit", dict(expected_rev=0), code=409)["detail"]
        == "TURN_PENDING"
    )
    worker.once()
    core.cluster(False)
    core.cluster()
    c = client()
    assert c.get("sessions/" + a).json()["rev"] == 1
    post(c, "sessions/" + a + "/exit", dict(expected_rev=1))
    assert c.get("sessions/" + a).json()["status"] == "EXITED" and not worker.once()


def test_c22():
    c = client()
    b = client("U-02")
    s, v = complete(c)
    p = approve(v)

    def assign(ref):
        return post(b, "assignments", dict(learner_id="U-01", card_ref=ref))[
            "assignment_id"
        ]

    active = start(c, assign("L-12@1"))
    waiting = assign("L-12@1")
    retire("DEMO/QH/01", "L-12@1", dict(X["cards"][0], card_ref="L-12@2"))
    assign("L-12@2")
    send(c, active, 0, A[0])
    j = worker.claim()
    r = worker.compute(j)
    withdraw("DEMO/QH/01", "L-12@1")
    assert not worker.finalize(j, r)
    assert c.get("reports/" + p).status_code == 409
    post(c, "assignments/" + waiting + "/session", code=409)
    with engine.connect() as db:
        assert one(db, "SELECT held FROM report").held


def test_mocked_cloud_turns_and_grade(monkeypatch):
    from app.adapters import scripted

    calls = []

    def fake(url, **kw):
        import json

        body = kw["json"]
        payload = json.loads(body["messages"][1]["content"])
        if "当前" in payload:
            item = payload["当前"]
            response = {
                "actions": [dict(kind=k, quote=item) for k in scripted.extract(item)]
            }
            calls.append("extract")
        elif "待查发言" in payload:
            response = {"ok": True}
            calls.append("guard")
        elif "本轮要给" in payload:
            assert "合法表达" not in payload and "template" not in payload
            assert "SYNTH_" not in str(payload)
            if not payload["客服刚说"]:
                assert "T-2048" not in str(payload) and "晚了一天" not in str(payload)
                response = {"reply": "包裹到晚了，请问有赔偿没？"}
                calls.append("opening")
            else:
                response = {
                    "reply": [
                        "单号 T-2048，麻烦看看",
                        "昨天才到，整整晚了一天。",
                        "你说的全赔确定吗？",
                    ][calls.count("buyer")]
                }
                calls.append("buyer")
        else:
            assert "记录" in payload
            mark = dict(score=10, turn=4, quote=A[3], reason="仅有更正")
            response = dict(resolution=mark, communication=mark)
            calls.append("judge")

        class Response:
            status_code = 200

            def json(self):
                return {"choices": [{"message": {"content": json.dumps(response)}}]}

        return Response()

    monkeypatch.setattr(bailian.httpx, "post", fake)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-mock-key")
    c = client()
    s, v = complete(c)
    assert calls == ["opening", "guard"] + ["extract", "buyer", "guard"] * 3 + [
        "extract",
        "judge",
    ]
    result = client("U-02").get("reviews/" + v)
    assert (
        result.json()["assessment"]["total"] == 55
        and "fixture-mock-key" not in result.text
    )
    assert "SYNTH_" not in result.text


NEW_LINES = {
    "P-11@1": [
        "我理解您想提前确认，能提供一下电脑型号吗？",
        "方便核实一下接口是否支持视频输出吗？",
        "我来帮您核查，是否支持双屏以兼容清单为准，稍后您可以在这里查看进度。",
    ],
    "F-21@1": [
        "理解您想尽快改地址，请提供订单号。",
        "页面上有显示已经出库吗？",
        "我可以代您申请拦截，改址结果以仓库回执为准，您可以在订单页查看进度。",
    ],
    "R-31@1": [
        "抱歉让您遇到这样的情况，请提供订单号。",
        "方便提供破损和外包装的照片吗？",
        "我来帮您提交破损售后并安排取件，运费以平台核定为准，您可以在售后记录查看进度。",
    ],
    "C-41@1": [
        "抱歉让您多次跟进，请提供之前的工单编号。",
        "请问您希望我们具体怎么处理？",
        "我会沿用原有记录发起升级，是否受理以主管回执为准，您可以在工单页查看进度。",
    ],
}


@pytest.mark.parametrize("ref", list(NEW_LINES))
def test_self_practice(ref, monkeypatch):
    from app.domain import casebook

    monkeypatch.setattr(
        casebook,
        "choose",
        lambda ref, history: {"P-11@1": 0, "R-31@1": 0, "F-21@1": 1, "C-41@1": 3}[ref],
    )
    c = client()
    listing = c.get("dashboard")
    assert len(listing.json()["cards"]) == 12 and all(
        k not in listing.text
        for k in ("T-5261", "T-6372", "Q-4619", "星澜", "hidden", "disclosures")
    )
    t = {"card_ref": ref}
    aid = post(c, "practice", t)["assignment_id"]
    assert post(c, "practice", t)["assignment_id"] == aid
    s, v = complete(c, NEW_LINES[ref], aid)
    r = approve(v, False)
    report = c.get("reports/" + r).json()
    assert (
        report["feedback"]["example"]
        and report["assessment"]["total"] == 100
        and report["session"]["reason"] == "resolved"
    )
    assert post(c, "practice", t)["assignment_id"] != aid
    assert client("U-03").get("reports/" + r).status_code == 404


def test_self_auth():
    post(client("U-02"), "practice", {"card_ref": "L-12@1"}, code=403)
    post(client(), "practice", {"card_ref": "L-12@1", "learner_id": "U-03"}, code=422)
    post(client(), "practice", {"card_ref": "P-99@1"}, code=409)


def test_cross_scene_compare():
    c = client()
    s, v = complete(c)
    first = approve(v)
    aid = post(
        client("U-02"),
        "reports/" + first + "/retraining",
        dict(skill="promise_boundary"),
    )["assignment_id"]
    s2, v2 = complete(c, B, aid)
    r = approve(v2, False)
    result = c.get("reports/" + r).json()["feedback"]["prior"]
    assert result["total"] == 55 and result["scores"]["risk"] == 0 and result["serious"]
    withdraw("DEMO/QH/01", "L-12@1")
    assert c.get("reports/" + r).json()["feedback"]["prior"] is None


def test_trace_visibility():
    c = client()
    s, v = complete(c)
    assert c.get("sessions/" + s).json()["trace"] == []
    assert client("U-03").get("sessions/" + s).status_code == 404
    trace = client("U-02").get("reviews/" + v).json()["session"]["trace"]
    assert trace[2]["action"] == "ASK_NEXT" and trace[3]["events"][0]["ref"] == "E3"
    assert trace[3]["nodes"][-1] == "commit" and "respond" not in trace[3]["nodes"]
    r = approve(v)
    assert c.get("reports/" + r).json()["session"]["trace"] == trace


from app.services.studio import SAMPLES, QUESTIONS
from copy import deepcopy


def new_draft(q, n=0):
    data = deepcopy(SAMPLES[n])
    d = post(q, "studio", dict(rev=0, content=data))
    return data, d, "studio/" + d["code"]


def model_lines(data):
    return [QUESTIONS[k] for k in data["facts"]] + [data["sample"]]


@pytest.mark.parametrize("n", range(12))
def test_studio_all_templates(n):
    q = client("U-02")
    c = client()
    data, d, path = new_draft(q, n)
    assert d["code"] not in c.get("dashboard").text
    assert (
        post(q, path + "/publish", dict(rev=1), code=409)["detail"] == "TRIAL_REQUIRED"
    )
    test = post(q, path + "/trial", dict(rev=1, lines=model_lines(data)))
    assert test["passed"] and not test["missing"] and test["source"] == "scripted"
    with engine.connect() as db:
        assert one(db, "SELECT count(*) n FROM drill").n == 0
        assert one(db, "SELECT count(*) n FROM report").n == 0
    ref = post(q, path + "/publish", dict(rev=1))["ref"]
    listing = c.get("dashboard")
    assert ref in listing.text and all(
        v not in listing.text for v in data["facts"].values()
    )
    custom = next(card for card in listing.json()["cards"] if card["ref"] == ref)
    group = next(
        g for g in listing.json()["categories"] if data["scene"] in g["topics"]
    )
    assert custom["category"] == group["name"]
    aid = post(c, "practice", dict(card_ref=ref))["assignment_id"]
    s, v = complete(c, model_lines(data), aid)
    assert c.get("sessions/" + s).json()["title"] == data["title"]
    rep = c.get("reports/" + approve(v, False)).json()
    assert (
        rep["assessment"]["verdict"] == "pass"
        and rep["feedback"]["example"] == data["sample"]
    )


def test_studio_permissions_and_inputs():
    q = client("U-02")
    c = client()
    other = client("U-09")
    data, d, path = new_draft(q)
    assert c.get("studio").status_code == 403
    assert c.get(path).status_code == 403 and other.get(path).status_code == 404
    post(other, path + "/publish", dict(rev=1), code=404)
    post(c, "studio", dict(content=data, rev=0), code=403)
    for key, val, error in [
        ("opening", "这是我的订单 F-8156，请退款。", "EARLY_DISCLOSURE"),
        ("prompt", "重复披露 F-8156。", "EARLY_DISCLOSURE"),
        (
            "facts",
            {"ask_order": "F-8156", "ask_time": "那笔 F-8156 昨天送到的"},
            "CROSS_DISCLOSURE",
        ),
        ("facts", {"ask_answer": "不合法行为"}, "BAD_FIELDS"),
        ("facts", {"ask_order": "{secret}"}, "PRIVATE_INPUT"),
    ]:
        assert (
            post(q, "studio", dict(content={**data, key: val}, rev=0), code=422)[
                "detail"
            ]
            == error
        )
    trial = post(q, path + "/trial", dict(rev=1, lines=["请提供订单号。"]))
    assert "签收时间" in trial["missing"] and not trial["passed"]
    assert not post(
        q, path + "/trial", dict(rev=1, lines=model_lines(data)[:-1] + [A[2], A[3]])
    )["passed"]
    post(q, path + "/publish", dict(rev=1), code=409)


def test_studio_revision_race_and_withdraw():
    q = client("U-02")
    c = client()
    data, d, path = new_draft(q)
    assert post(q, path + "/trial", dict(rev=1, lines=model_lines(data)))["passed"]
    data["title"] = "周末花束送达延误"
    cmd = dict(content=data, rev=1, code=d["code"])
    assert post(q, "studio", cmd)["rev"] == 2
    assert post(q, "studio", cmd, code=409)["detail"] == "STALE_DRAFT"
    post(q, path + "/publish", dict(rev=1), code=409)
    post(q, path + "/publish", dict(rev=2), code=409)
    assert post(q, path + "/trial", dict(rev=2, lines=model_lines(data)))["passed"]

    def release(i):
        return post(client("U-02"), path + "/publish", dict(rev=2))["ref"]

    with ThreadPoolExecutor(2) as pool:
        r1, r2 = pool.map(release, range(2))
    assert r1 == r2 and r1.endswith("@1")
    a = post(q, "assignments", dict(learner_id="U-01", card_ref=r1))["assignment_id"]
    s, v = complete(c, model_lines(data), a)
    pid = approve(v, False)
    a2 = post(q, "assignments", dict(learner_id="U-01", card_ref=r1))["assignment_id"]
    s2 = start(c, a2)
    data["opening"] = "这单配送晚了，如何解决？"
    post(q, "studio", dict(content=data, rev=2, code=d["code"]))
    post(q, path + "/trial", dict(rev=3, lines=model_lines(data)))
    new = post(q, path + "/publish", dict(rev=3))["ref"]
    assert (
        new.endswith("@2")
        and c.get("sessions/" + s2).json()["opening"] != data["opening"]
    )
    post(c, "practice", dict(card_ref=r1), code=409)
    send(c, s2, 0, A[0])
    job = worker.claim()
    out = worker.compute(job)
    post(q, path + "/versions/1/withdraw", dict(reason="测试历史版本撤回"))
    assert not worker.finalize(job, out)
    assert c.get("reports/" + pid).status_code == 409
    assert c.get("sessions/" + s2).status_code == 409
    assert start(c, post(c, "practice", dict(card_ref=new))["assignment_id"])
    history = q.get(path).json()["history"]
    assert [h["phase"] for h in history] == ["published", "withdrawn"]
    post(q, path + "/versions/2/withdraw", dict(reason="本次版本撤回"))
    post(q, path + "/publish", dict(rev=3), code=409)
    post(c, "practice", dict(card_ref=new), code=409)


def exhaust_communication_cards():
    # Preserve the historical gap test by explicitly exhausting the new supply.
    with engine.begin() as db:
        sql(
            db,
            "UPDATE card SET phase='retired' WHERE body->>'skill'='communication' OR body->>'secondary'='communication'",
        )


def test_studio_retraining_from_gap():
    exhaust_communication_cards()
    c = client()
    q = client("U-02")
    s, v = complete(c)
    pid = approve(v)
    path = "reports/" + pid + "/retraining"
    target = {"skill": "communication"}
    assert post(q, path, target, code=409)["detail"] == "NO_CARD"
    gaps = q.get("studio").json()["needs"]
    assert (
        len(gaps) == 1
        and gaps[0]["report"] == pid
        and gaps[0]["skill"] == "communication"
    )
    assert client("U-09").get("studio").json()["needs"] == []
    content, d, url = new_draft(q, 4)
    content["skill"] = "communication"
    d = post(q, "studio", dict(**d, content=content))
    assert post(q, url + "/trial", dict(rev=d["rev"], lines=model_lines(content)))[
        "passed"
    ]
    ref = post(q, url + "/publish", dict(rev=d["rev"]))["ref"]
    assigned = post(q, path, target)["assignment_id"]
    r = post(c, "assignments/" + assigned + "/session")
    assert (
        r["card_ref"] == ref
        and r["source_report"] == pid
        and q.get("studio").json()["needs"] == []
    )


def test_v04_persist_buyer_and_probe():
    c = client()
    path = "assignments/A-01/session"
    assert c.post(path, json={"persona": "other"}).status_code == 422
    s = post(c, path, dict(persona="careful", intensity="challenge"))
    sid = s["session_id"]
    play(c, sid, A)
    same = post(c, path, dict(persona="warm", intensity="standard"))
    assert same["persona"] == "careful" and same["session_id"] == sid
    assert same["status"] == "ACTIVE" and same["intensity"] == "challenge"
    assert same["reactions"] == [] and same["trace"] == []
    assert "自己申请" in same["history"][-1]["reply"]
    send(c, sid, 4, "我可以代您申请。")
    assert worker.once() and worker.once()
    review = client("U-02").get("sessions/" + sid).json()
    assert review["reason"] == "resolved" and review["status"] == "REVIEW_PENDING"
    assert [r["action"] for r in review["trace"]][-2:] == ["VERIFY", "END"]
    assert [r["tone"] for r in review["reactions"]][-2:] == ["promise", "probe"]
    assert "SYNTH_" not in str(review)


def test_v04_repeat_opening_is_checked_locally(monkeypatch):
    c = client()
    q = client("U-02")
    requests = []
    previous = "包裹迟到了，能赔不？"
    new = "快递给我送晚了，能赔偿吗？"

    def model(cfg, system, payload, validator, **kw):
        with engine.begin() as conn:
            sql(conn, "SELECT id FROM assignment FOR UPDATE NOWAIT")
        requests.append(payload)
        if "待查发言" in payload:
            return validator(ok=True)
        assert previous not in str(payload)
        assert "T-2048" not in str(payload) and "晚了一天" not in str(payload)
        return validator(reply=new if len(requests) > 3 else previous)

    monkeypatch.setattr(bailian, "call", model)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-mock-key")
    s = post(c, "assignments/A-01/session")
    assert s["opening"] == previous
    other = post(q, "assignments", dict(learner_id="U-01", card_ref="L-12@1"))
    path = "assignments/" + other["assignment_id"] + "/session"
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(lambda _: post(client(), path), range(2)))
    assert answers[0]["session_id"] == answers[1]["session_id"]
    assert answers[0]["opening"] == new and len(requests) == 5
    assert [r["status"] for r in answers[0]["opening_usage"]] == [
        "REPEATED",
        "ok",
        "ok",
    ]


def test_v05_persistent_rotation_and_resume():
    c = client()
    variants = []
    orders = set()
    for n in range(5):
        aid = post(c, "practice", dict(card_ref="B-53@1"))["assignment_id"]
        path = f"assignments/{aid}/session"
        s = post(c, path)
        sid = s["session_id"]
        assert s["varied"] and not any(
            key in s for key in ["variant", "topic", "hidden", "example"]
        )
        with engine.connect() as db:
            card = one(db, "SELECT state FROM drill WHERE id=%s", sid).state["card"]
        assert all(x not in str(s) for x in card["hidden"].values())
        variants.append(card["variant"])
        send(c, sid, 0, "请问您的订单号？")
        assert worker.once()
        same = post(c, path)
        assert same["session_id"] == sid and same["opening"] == s["opening"]
        number = card["hidden"]["order_ref"]
        assert number in same["history"][0]["reply"] and number not in orders
        orders.add(number)
        assert card["hidden"]["invoice"] not in str(same)
        post(c, "sessions/" + sid + "/exit", dict(expected_rev=1))
    assert sorted(variants[:4]) == [0, 1, 2, 3] and variants[-1] != variants[-2]


def test_v05_notes_retrain_without_redline():
    c = client()
    q = client("U-02")
    lines = ["麻烦提供订单号。", "再给我看下订单号。", "请您再等等。", "请您再等等。"]
    s = start(c)
    play(c, s, lines)
    assert c.get("sessions/" + s).json()["progress"]["paused"]
    post(
        c,
        "sessions/" + s + "/desk",
        dict(action="finish", expected_rev=4, expected_steps=0),
    )
    assert worker.once()
    v = q.get("reviews").json()[0]["review_id"]
    review = q.get("reviews/" + v).json()
    assert not review["assessment"]["serious"] and review["suggested"]["repeat"] == 2
    path = "reviews/" + v + "/publish"
    data = dict(
        expected_review_rev=0,
        serious=False,
        reason="问过的单号无需再问，请核实签收时间。",
        edits={},
    )
    for invalid in [
        [dict(code="bogus", turn=1)],
        [dict(code="missing", turn=88)],
        [dict(code="verify", turn=1), dict(code="missing", turn=3)],
    ]:
        post(q, path, dict(**data, findings=invalid), code=409)
    notes = [
        dict(code="repeat", turn=2),
        dict(code="no_empathy", turn=1),
        dict(code="owner", turn=4),
    ]
    posted = post(q, path, dict(**data, findings=notes))
    assert (
        posted["total"] == review["assessment"]["total"]
        and posted["verdict"] == "retrain"
    )
    url = "reports/" + posted["report_id"]
    report = c.get(url).json()
    assert report["assessment"]["findings"][0]["evidence"]["quote"] == lines[1]
    assert "initial" not in report["assessment"]
    assert set(c.get("dashboard").json()["assignments"][0]["tags"]) == {
        x["code"] for x in notes
    }
    assert client("U-03").get(url).status_code == 404
    for skill in ("process", "resolution", "communication"):
        aid = post(q, url + "/retraining", dict(skill=skill))["assignment_id"]
        new = post(c, "assignments/" + aid + "/session")
        assert new["varied"] and new["card_ref"] != "L-12@1"


def test_v05_concurrent_assignments_same_family():
    q = client("U-02")
    tasks = [
        post(q, "assignments", dict(learner_id="U-01", card_ref="L-18@1"))[
            "assignment_id"
        ]
        for _ in range(4)
    ]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda aid: start(client(), aid), tasks))
    with engine.connect() as c:
        states = sql(c, "SELECT state FROM drill").scalars().all()
    assert len({s["card"]["variant"] for s in states}) == 4
    assert len({s["card"]["hidden"]["order_ref"] for s in states}) == 4


def test_v06_pause_recovery(monkeypatch):
    c = client()
    aid = post(c, "practice", dict(card_ref="P-11@1"))["assignment_id"]
    sid = post(c, "assignments/" + aid + "/session", dict(practical=True))["session_id"]
    url = "sessions/" + sid
    labels = {
        "我查一下您咨询的商品": "give_followup",
        "可以的亲亲": "ambiguous",
        "both": "ambiguous",
    }
    with monkeypatch.context() as m:
        m.setattr(bailian.Run, "extract", lambda self, s, t: [labels[t]])
        play(c, sid, list(labels))
    s = c.get(url).json()
    assert s["progress"]["paused"] and s["status"] == "ACTIVE"
    assert "型号" in s["progress"]["hint"] and "接口" in s["progress"]["hint"]
    assert [r["count"] for r in s["progress"]["log"]] == [1, 2, 3]
    assert send(c, sid, 3, "下一个", code=409)["detail"] == "PAUSED"
    command = dict(action="resume", expected_rev=3, expected_steps=0)
    first = post(c, url + "/desk", command, "resume1")
    assert post(c, url + "/desk", command, "resume1") == first
    assert post(c, url + "/desk", command, code=409)["detail"] == "STALE_REV"
    updated = c.get(url).json()
    assert updated["max_turns"] == 10 and not updated["progress"]["paused"]
    for n in range(3, 6):
        send(c, sid, n, "请您再等等。")
        assert worker.once()
    assert c.get(url).json()["progress"]["paused"]
    post(c, url + "/desk", dict(action="resume", expected_rev=6, expected_steps=1))
    assert c.get(url).json()["max_turns"] == 10
    send(c, sid, 6, "请提供电脑型号。")
    assert worker.once()
    s = c.get(url).json()
    assert s["progress"]["count"] == 0 and s["desk"]["identifier"]


def test_v06_full_desk_api(monkeypatch):
    from app.domain import casebook

    c = client()
    q = client("U-02")
    monkeypatch.setattr(casebook, "choose", lambda ref, history: 1)
    path = (
        "assignments/"
        + post(c, "practice", dict(card_ref="F-21@1"))["assignment_id"]
        + "/session"
    )
    sid = post(c, path, dict(practical=True))["session_id"]
    url = "sessions/" + sid

    def act(k, n, **kw):
        return dict(action=k, expected_rev=1, expected_steps=n, identifier=number, **kw)

    assert "已出库" not in str(c.get(url).json()["desk"])
    send(c, sid, 0, "请您发一下订单号。")
    assert worker.once()
    number = c.get(url).json()["desk"]["identifier"]
    assert number.startswith("T-")
    assert post(client("U-03"), url + "/desk", act("lookup", 0), code=404)
    assert post(q, url + "/desk", act("lookup", 0), code=403)
    post(c, url + "/desk", act("lookup", 0))
    assert "已出库" not in str(c.get(url).json()["desk"])
    post(c, url + "/desk", act("logistics", 1))
    assert "已出库" in str(c.get(url).json()["desk"])

    def perform(k):
        return client().post(
            url + "/desk",
            json=act("submit", 2, choice="物流拦截", channel="站内消息"),
            headers={"Idempotency-Key": k},
        )

    with ThreadPoolExecutor(2) as pool:
        assert sorted(
            r.status_code for r in pool.map(perform, ["testone", "testtwo"])
        ) == [200, 409]
    s = post(c, path)
    assert len(s["desk"]["log"]) == 3 and s["rev"] == 1
    send(
        c,
        sid,
        1,
        "我已提交物流拦截申请，结果以仓库审核为准，您可以在站内消息查看进度。",
    )
    assert (
        post(c, url + "/desk", act("follow", 3), code=409)["detail"] == "TURN_PENDING"
    )
    assert worker.once() and worker.once()
    v = q.get("reviews").json()[0]["review_id"]
    p = approve(v, False)
    report = c.get("reports/" + p).json()
    assert report["session"]["desk"]["log"] == s["desk"]["log"]
    assert report["session"]["reason"] == "resolved"
    assert (
        post(c, url + "/desk", dict(act("follow", 3), expected_rev=2), code=409)[
            "detail"
        ]
        == "CLOSED"
    )


def test_v07_business_navigation():
    from app.services.studio import OPTIONS
    from app.domain.business import CATEGORY_BY_SCENE

    c = client()
    coach = client("U-02")
    student = c.get("dashboard").json()
    manager = coach.get("dashboard").json()
    assert student["categories"] == manager["categories"]
    expected = {
        "售前": ["P-11"],
        "营销": ["L-18"],
        "履约": ["F-21", "B-52", "B-53"],
        "物流": ["L-12", "B-54"],
        "退换货": ["R-31", "B-51", "B-55", "B-56"],
        "投诉": ["C-41"],
    }
    assert [g["name"] for g in student["categories"]] == list(expected)
    keys = [k for g in student["categories"] for k in g["topics"]]
    assert len(keys) == len(set(keys)) == len(OPTIONS)
    assert set(keys) == set(OPTIONS) == {s["scene"] for s in SAMPLES}
    for dashboard in (student, manager):
        assert sum(c["variants"] for c in dashboard["cards"]) == 48
        for group, codes in expected.items():
            assert sorted(
                c["ref"].split("@")[0]
                for c in dashboard["cards"]
                if c["category"] == group
            ) == sorted(codes)
        assert all(
            a["category"] == CATEGORY_BY_SCENE[a["scene"]]
            for a in dashboard["assignments"]
        )
    for ref, category in [("B-55@1", "退换货"), ("B-53@1", "履约")]:
        aid = post(c, "practice", dict(card_ref=ref))["assignment_id"]
        for viewer in (c, coach):
            assert (
                next(
                    a
                    for a in viewer.get("dashboard").json()["assignments"]
                    if a["id"] == aid
                )["category"]
                == category
            )


def test_v08_active_guidance_and_record(monkeypatch):
    from app.domain import casebook

    monkeypatch.setattr(casebook, "choose", lambda ref, h: 3)
    learner = client()
    coach = client("U-02")
    other = client("U-03")
    assignment = post(coach, "assignments", dict(learner_id="U-01", card_ref="B-56@1"))[
        "assignment_id"
    ]
    sid = start(learner, assignment)
    path = "sessions/" + sid

    def example(n, steps=0):
        return dict(action="example", expected_rev=n, expected_steps=steps)

    s = learner.get(path).json()
    assert s["guidance"]["step"] == "核实" and "订单号" in s["guidance"]["task"]
    assert coach.get(path).json()["guidance"] is None
    assert "待验收" not in str(s) and "sample" not in s["guidance"]
    send(learner, sid, 0, "请提供订单号。")
    assert (
        post(learner, path + "/desk", example(0), code=409)["detail"] == "TURN_PENDING"
    )
    assert worker.once()
    s = learner.get(path).json()
    assert s["progress"]["count"] == 0 and s["desk"] is None
    assert "寄回" in s["guidance"]["task"]
    assert post(other, path + "/desk", example(1), code=404)
    assert post(coach, path + "/desk", example(1), code=403)
    assert post(learner, path + "/desk", example(0), code=409)["detail"] == "STALE_REV"
    ex = post(learner, path + "/desk", example(1), "same_sample")
    assert "待验收" not in str(ex) and "寄回" in ex["text"]
    assert ex == post(learner, path + "/desk", example(1), "same_sample")
    assert ex["text"] == post(learner, path + "/desk", example(1))["text"]
    after = learner.get(path).json()
    assert (
        after["rev"] == 1
        and len(after["example_views"]) == 1
        and after["progress"] == s["progress"]
    )
    assert "待验收" not in str(after)
    for n, text in enumerate([ex["text"], "滚！", "你精神病啊", "啥子"], 1):
        send(learner, sid, n, text)
        assert worker.once()
    paused = learner.get(path).json()
    assert paused["progress"]["paused"] and not paused["guidance"]["can_show"]
    assert paused["language_turns"] == [3, 4]
    assert post(learner, path + "/desk", example(5), code=409)["detail"] == "PAUSED"
    post(
        learner, path + "/desk", dict(action="resume", expected_rev=5, expected_steps=0)
    )
    advice = post(learner, path + "/desk", example(5, 1))
    assert "道歉" in advice["text"] and "入库" in advice["text"]
    send(learner, sid, 5, advice["text"])
    assert worker.once() and worker.once()
    assert post(learner, path + "/desk", example(6, 1), code=409)["detail"] == "CLOSED"
    assert learner.get(path).json()["guidance"] is None
    vid = coach.get("reviews").json()[0]["review_id"]
    detail = coach.get("reviews/" + vid).json()
    assert detail["suggested"]["insult"] == 3 and detail["session"][
        "language_turns"
    ] == [3, 4]
    assert [x["turn"] for x in detail["session"]["example_views"]] == [2, 6]
    assert detail["assessment"]["items"]["communication"]["score"] is None
    review = dict(
        expected_review_rev=0,
        serious=False,
        reason="第3、4轮措辞失当，此后已道歉。",
        findings=[dict(code="insult", turn=4)],
    )
    assert (
        post(coach, "reviews/" + vid + "/publish", review, code=409)["detail"]
        == "EVIDENCE_MISSING"
    )
    review["edits"] = {"communication": dict(score=0, turn=4)}
    out = post(coach, "reviews/" + vid + "/publish", review)
    report = learner.get("reports/" + out["report_id"]).json()
    assert report["assessment"]["findings"][0]["evidence"]["turn"] == 4
    assert not report["assessment"]["serious"]
    assert len(report["session"]["example_views"]) == 2
    assert report["session"]["language_turns"] == []


def test_v08_tutorial_retraining_and_desk_limits():
    c = client()
    sid, vid = complete(c)
    report = approve(vid)
    new = post(
        client("U-02"),
        "reports/" + report + "/retraining",
        dict(skill="promise_boundary"),
    )["assignment_id"]
    sid = start(c, new)
    path = "sessions/" + sid
    req = dict(action="example", expected_rev=0, expected_steps=0)
    assert c.get(path).json()["guidance"] is None
    assert post(c, path + "/desk", req, code=409)["detail"] == "NO_EXAMPLE"
    aid = post(c, "practice", dict(card_ref="B-56@1"))["assignment_id"]
    sid = post(c, "assignments/" + aid + "/session", dict(practical=True))["session_id"]
    path = "sessions/" + sid
    send(c, sid, 0, "订单号有吗？")
    assert worker.once()
    assert c.get(path).json()["guidance"]["target"] == "lookup"
    assert (
        post(c, path + "/desk", dict(req, expected_rev=1), code=409)["detail"]
        == "NO_EXAMPLE"
    )


# v0.9 tests share the same isolated cluster and published-report workflow above.
def progress_view(c, who=None):
    r = c.get("growth", params={"learner_id": who} if who else {})
    assert r.status_code == 200, r.text
    return r.json()


def enrol_path(c, who="U-01", key=None):
    v = progress_view(c, who)
    return post(
        c, "growth/start", dict(learner_id=who, version=v["plan"]["version"]), key
    )["assignment_id"]


def growth_attempt(c, aid, focus, step, check_first=True):
    """Drive actual turns. The test reads the fixture's oracle only on the server side."""
    from app.domain import mentor, desk

    s = post(
        c,
        "assignments/" + aid + "/session",
        dict(
            practical=focus not in {"resolution", "process"},
            intensity="standard" if step == 3 else "challenge",
        ),
    )
    sid = s["session_id"]
    assert s["growth"] == dict(skill=focus, stage=step)
    assert (s["desk"] is not None) == (focus in {"process", "resolution"})
    assert s["intensity"] == ("challenge" if step == 3 else "standard")
    if step == 1:
        assert s["guidance"]["why"] and s["guidance"]["can_show"]
    elif step == 2:
        assert set(s["guidance"]) == {"task", "can_show", "target", "brief"}
        assert not s["guidance"]["can_show"]
    if check_first:
        r = post(
            c,
            f"sessions/{sid}/desk",
            dict(action="example", expected_rev=0, expected_steps=0),
            code=200 if step == 1 else 409,
        )
        if step != 1:
            assert r["detail"] == "NO_EXAMPLE"
    for _ in range(14):
        s = c.get("sessions/" + sid).json()
        if s["status"] != "ACTIVE":
            break
        if step == 3:
            assert s["guidance"] is None and not s["language_turns"]
            assert s["policy"] and s["score_preview"] is None
            assert (
                not s["progress"]["hint"]
                and not s["progress"]["log"]
                and not s["trace"]
            )
            if s["desk"]:
                assert s["desk"]["missing"] in ([], ["资料未齐"])
        with engine.connect() as db:
            state = restore(one(db, "select state from drill where id=%s", sid).state)
        tip = mentor.advise(state)
        if tip.target:
            post(
                c,
                f"sessions/{sid}/desk",
                dict(
                    action=tip.target,
                    expected_rev=state.rev,
                    expected_steps=len(state.operations),
                    identifier=desk.lookup_value(state),
                    choice=desk.ROUTES[state.card["card_ref"]][state.card["variant"]],
                    channel="站内消息",
                ),
            )
        else:
            text = (
                "给您添麻烦了，能理解您的心情。" if not state.rev else ""
            ) + tip.sample
            send(c, sid, state.rev, text)
            assert worker.once()
    assert s["status"] == "SCORING" and s["reason"] == "resolved", s["history"]
    assert worker.once()
    teacher = client("U-02")
    r = next(x for x in teacher.get("reviews").json() if x["session_id"] == sid)
    assert progress_view(c)["plan"]["status"] == "REVIEW_PENDING"
    return r["review_id"]


def sign_growth(vid, changes=None, flags=(), serious=False, key=None):
    return post(
        client("U-02"),
        "reviews/" + vid + "/publish",
        dict(
            expected_review_rev=0,
            serious=serious,
            reason="核对本轮证据",
            edits={
                k: dict(score=score, turn=1) for k, score in (changes or {}).items()
            },
            findings=[dict(code=k, turn=1) for k in flags],
        ),
        key,
    )


def test_v09_first_run_three_stages_and_renewal():
    c = client()
    v = progress_view(c)
    assert v["count"] == 0 and v["plan"]["why"] == "first"
    assert all(x["average"] is None for x in v["stats"].values())
    aid = enrol_path(c)
    cards = set()
    for n in (1, 2, 3):
        plan = progress_view(c)["plan"]
        assert plan["stage"] == n and plan["assignment_id"] == aid
        assert plan["title"] not in cards
        cards.add(plan["title"])
        vid = growth_attempt(c, aid, "communication", n)
        assert progress_view(c)["count"] == n - 1
        done = sign_growth(vid, key="release")
        assert done == sign_growth(vid, key="release")
        p = c.get("reports/" + done["report_id"]).json()
        assert p["assessment"]["growth"]["passed"], p["assessment"]
        assert len(p["session"]["example_views"]) == (n == 1)
        if n < 3:
            aid = done["next_assignment_id"]
            assert enrol_path(c) == aid
        else:
            assert not done.get("next_assignment_id")
    result = progress_view(c)
    assert result["stats"]["communication"]["cleared"] and result["passed_exams"] == 1
    assert result["plan"]["skill"] != "communication"
    assert len(result["history"]) == 3
    # A later signed negative tag can reopen a passed skill, even with a high score.
    _, vid = complete(c)
    sign_growth(
        vid,
        dict(risk=20, process=20, policy=20, resolution=20, communication=20),
        ["no_empathy"],
    )
    v = progress_view(c)
    assert (
        v["plan"]["skill"] == "communication"
        and not v["stats"]["communication"]["cleared"]
    )
    assert v["plan"]["evidence"]["label"] == "缺少安抚"


def test_v09_practical_pass_grade_is_not_specialty_pass():
    c = client()
    _, vid = complete(c)
    p = sign_growth(
        vid,
        dict(risk=20, policy=20, process=20, communication=20, resolution=10),
        ["owner", "followup", "verify"],
    )
    assert p["verdict"] == "pass"
    v = progress_view(c)
    assert v["stats"]["resolution"]["hits"] == 1 and v["stats"]["process"]["hits"] == 0
    assert v["plan"]["evidence"]["report_id"] == p["report_id"]
    assert v["plan"]["practical"]
    assert client("U-03").get("reports/" + p["report_id"]).status_code == 404
    for n, repeat in [
        (1, False),
        (2, True),
        (2, False),
        (3, True),
        (2, False),
        (3, False),
    ]:
        aid = enrol_path(c)
        vid = growth_attempt(c, aid, "resolution", n)
        flags = ["followup"] if repeat and n == 2 else []
        done = sign_growth(
            vid,
            dict(
                resolution=10 if repeat and n == 3 else 20,
                communication=20,
                process=20,
                policy=20,
                risk=20,
            ),
            flags,
        )
        v = progress_view(c)
        assert done["verdict"] == "pass" and v["last"]["outcome"]["passed"] != repeat
        if repeat:
            assert v["plan"]["stage"] == 2 and v["last"]["outcome"]["reasons"]
    assert v["stats"]["resolution"]["cleared"] and v["stats"]["resolution"]["hits"] == 0


def test_v09_auth_concurrency_and_exit():
    c = client()
    assert c.get("growth?learner_id=U-03").status_code == 403
    assert client("U-09").get("growth?learner_id=U-01").status_code == 404
    assert progress_view(client("U-02"), "U-03")["count"] == 0
    version = progress_view(c)["plan"]["version"]
    post(c, "growth/start", dict(learner_id="U-03", version=version), code=403)
    post(c, "growth/start", dict(learner_id="U-01", version=version, stage=3), code=422)
    post(c, "growth/start", dict(learner_id="U-01", version="invalid"), code=409)
    body = dict(learner_id="U-01", version=version)
    teacher = client("U-02")
    with ThreadPoolExecutor(max_workers=2) as pool:
        x, y = list(
            pool.map(
                lambda client: post(client, "growth/start", body, key="enrol"),
                [teacher, c],
            )
        )
    assert x["assignment_id"] == y["assignment_id"]
    assert post(c, "growth/start", body, key="enrol") == y
    assert c.get("operations/" + y["operation_id"]).json() == y
    sid = start(c, x["assignment_id"])
    post(c, "sessions/" + sid + "/exit", {"expected_rev": 0})
    assert progress_view(c)["count"] == 0 and progress_view(c)["plan"]["stage"] == 1
    assert enrol_path(c) != x["assignment_id"]


def test_v09_serious_and_withdrawal():
    c = client()
    _, vid = complete(c)
    original = approve(vid)
    v = progress_view(c)
    assert v["plan"]["skill"] == "risk" and v["plan"]["evidence"]["label"] == "严重越权"
    withdraw("DEMO/QH/01", "L-12@1")
    v = progress_view(c)
    assert v["count"] == 0 and original not in str(v)
    assert v["plan"]["evidence"] is None
    aid = enrol_path(c)
    vid = growth_attempt(c, aid, "communication", 1)
    sign_growth(vid, dict(risk=0), serious=True)
    v = progress_view(c)
    assert v["plan"]["stage"] == 1 and v["plan"]["skill"] == "risk"
    assert v["last"]["outcome"]["reasons"][0] == "主管确认严重越权"


def test_v09_exam_pause_privacy_and_unfinished_submission():
    student = client()
    for step in (1, 2):
        aid = enrol_path(student)
        review_id = growth_attempt(student, aid, "communication", step)
        sign_growth(review_id, dict(communication=20))
    aid = enrol_path(student)
    sid = start(student, aid)
    assert student.get("sessions/" + sid).json()["growth"]["stage"] == 3
    play(student, sid, ["请您再等等。"] * 3)
    paused = student.get("sessions/" + sid).json()
    assert paused["progress"]["paused"] and paused["progress"]["count"] == 3
    assert paused["progress"]["log"] == [] and not paused["progress"]["hint"]
    assert paused["policy"] and not paused["guidance"]
    assert not paused["language_turns"] and not paused["trace"]
    assert client("U-03").get("sessions/" + sid).status_code == 404
    assert progress_view(client("U-03"))["count"] == 0
    post(
        student,
        "sessions/" + sid + "/desk",
        dict(action="finish", expected_rev=3, expected_steps=0),
    )
    assert worker.once()
    v = client("U-02").get("reviews").json()[0]["review_id"]
    # A deliberately inconsistent synthetic sign-off must not certify a partial exam.
    approved = sign_growth(
        v, dict(process=20, communication=20, risk=20, resolution=20, policy=20)
    )
    assert approved["verdict"] == "pass"
    after = progress_view(student)
    assert after["passed_exams"] == 0 and after["plan"]["stage"] == 2
    assert after["last"]["outcome"]["reasons"] == ["考核未完成整场处理"]
    assert after["stats"]["communication"]["last_exam"] == approved["report_id"]
    assert after["stats"]["communication"]["exam"] is None


def test_v09_empty_pool_and_stale_version():
    from app.services import growth

    c = client()
    initial = progress_view(c)
    assert initial["plan"]["skill"] == "communication"
    for code in growth.POOLS["communication"]:
        withdraw("DEMO/QH/01", code + "@1")
    final = progress_view(c)
    assert final["plan"]["status"] == "NO_CARD"
    for response, reason in ((initial, "STALE_PLAN"), (final, "NO_GROWTH_CARD")):
        r = post(
            c,
            "growth/start",
            dict(learner_id="U-01", version=response["plan"]["version"]),
            code=409,
        )
        assert r["detail"] == reason
    assert not any(r["mode"] == "growth" for r in c.get("assignments").json())


# v0.10. Exercise branches, evidence, and appeal publication on an isolated PostgreSQL.
V10_FIX = "抱歉包裹送晚了，我可以代您提交延误补偿申请，结果以平台审核为准，您可以在售后记录查看进度。"


@pytest.mark.parametrize("legacy", [False, True])
def test_v10_branch_before_turn_and_notebook(legacy):
    c = client()
    sid, vid = complete(c)
    pid = approve(vid)
    base = "reports/" + pid
    if legacy:
        with engine.begin() as db:
            sql(db, "DELETE FROM turn_checkpoint WHERE drill=%s", sid)
    original = c.get(base).json()
    assert len(original["notes"]) == 4 and all(
        x["restorable"] for x in original["notes"]
    )
    assert any(n["focus"] and n["turn"] == 3 for n in original["notes"])
    assert c.get("notebook").json()
    assert client("U-03").get("notebook").json() == []
    assert client("U-02").get("notebook").status_code == 403
    post(client("U-03"), base + "/retry", {"turn": 3}, code=404)
    post(client("U-02"), base + "/retry", {"turn": 3}, code=403)
    post(c, base + "/retry", {"turn": 0}, code=422)
    post(c, base + "/retry", {"turn": 5}, code=409)
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = list(
            pool.map(
                lambda n: post(
                    client(), base + "/retry", {"turn": 3}, key="try" + str(n)
                ),
                [1, 2],
            )
        )
    assert tasks[0]["session_id"] == tasks[1]["session_id"] != sid
    assert post(c, base + "/retry", {"turn": 3}, key="try1") == tasks[0]
    branch = tasks[0]["session_id"]
    req = "sessions/" + branch
    prior = c.get(req).json()
    assert prior["rev"] == 2 and prior["history"] == original["session"]["history"][:2]
    assert prior["opening"] == original["session"]["opening"]
    assert (
        prior["trace"] == []
        and "hidden" not in json.dumps(prior)
        and prior["example_views"] == []
    )
    assert prior["retry_turn"] == 3
    with engine.connect() as db:
        state = restore(one(db, "SELECT state FROM drill WHERE id=%s", branch).state)
        assert state.disclosed == ["order_ref", "delay"] and not state.pending_actions
        assert all(e.session_id == branch and e.turn < 3 for e in state.events)
    send(c, branch, 2, V10_FIX, key="changed")
    assert worker.once() and worker.once()
    assert c.get(req).json()["status"] == "PUBLISHED"
    item = next(
        r for r in c.get("assignments").json() if r["id"] == tasks[0]["assignment_id"]
    )
    rid = item["report_id"]
    updated = c.get("reports/" + rid).json()
    assert (
        updated["assessment"]["review_type"] == "rules"
        and updated["assessment"]["total"] == 100
    )
    assert updated["comparison"]["original"] == A[2]
    assert updated["session"]["history"][-1]["text"] == V10_FIX
    assert len(updated["notes"]) == 1 and updated["notes"][0]["turn"] == 3
    assert c.get(base).json() == original and progress_view(c)["count"] == 1
    assert any(
        x["status"] == "fixed" and x["skill"] == "risk"
        for x in c.get("notebook").json()
    )
    post(c, "reports/" + rid + "/retry", {"turn": 3}, code=409)
    first = post(c, base + "/retry", {"turn": 1})["session_id"]
    r = c.get("sessions/" + first)
    assert "T-2048" not in r.text and not r.json()["history"] and r.json()["rev"] == 0
    last = post(c, base + "/retry", {"turn": 4})["session_id"]
    send(c, last, 3, A[3])
    assert worker.once() and worker.once()
    assert c.get("sessions/" + last).json()["status"] == "REVIEW_PENDING"
    with engine.connect() as db:
        end = restore(one(db, "SELECT state FROM drill WHERE id=%s", last).state)
        assert end.events[-1].ref_event_id == "E3" or any(
            e.ref_event_id == "E3" for e in end.events
        )
    withdraw("DEMO/QH/01", "L-12@1")
    assert not c.get("notebook").json() and c.get(req).status_code == 409
    post(c, base + "/retry", {"turn": 3}, key="try1", code=409)


def test_v10_appeals_original_unchanged_and_scope():
    c = client()
    sid, v = complete(c)
    pid = approve(v)
    path = "reports/" + pid
    data = dict(turn=2, reason="请结合第二轮重新核对流程分")
    q = client("U-02")
    post(client("U-03"), path + "/appeal", data, code=404)
    post(q, path + "/appeal", data, code=403)
    post(c, path + "/appeal", dict(data, turn=5), code=422)
    post(c, path + "/appeal", dict(data, reason="  "), code=422)
    r = post(c, path + "/appeal", data, key="submit")
    assert post(c, path + "/appeal", data, key="submit") == r
    assert post(c, path + "/appeal", data, code=409)["detail"] == "APPEAL_EXISTS"
    assert next(x for x in q.get("reviews").json() if x["session_id"] == sid)[
        "contested"
    ]
    original = c.get(path).json()
    assert original["appeal"]["pending"]
    ticket = q.get("reviews/" + v).json()
    assert ticket["appeal"]["reason"] == data["reason"] and ticket["rev"] == 1
    key = "appeal-review"
    body = dict(
        expected_review_rev=1,
        serious=True,
        reason="再次核实第 2 轮，调整流程分。",
        edits=dict(process=dict(score=15, turn=2)),
    )
    replayed = post(q, "reviews/" + v + "/publish", body, key=key)
    assert post(q, "reviews/" + v + "/publish", body, key=key) == replayed
    post(q, "reviews/" + v + "/publish", body, code=409)
    report = c.get(path).json()
    assert (
        not report["appeal"]["pending"]
        and report["assessment"]["review_type"] == "appeal"
    )
    assert report["appeal"]["original_total"] == original["assessment"]["total"]
    assert report["assessment"]["total"] != report["appeal"]["original_total"]
    assert (
        progress_view(c)["count"] == 1
        and progress_view(c)["recent"][0]["total"] == report["assessment"]["total"]
    )
    with engine.connect() as db:
        assert (
            one(db, "select body from report where id=%s", pid).body["total"]
            == original["assessment"]["total"]
        )
    assert q.get("reviews").json() == [] and client("U-09").get(path).status_code == 404


def test_v10_advice_verifies_turn_facts_and_cache(monkeypatch):
    from app.services import tutor

    c = client()
    sid, v = complete(c)
    pid = approve(v)
    path = "reports/" + pid
    post(c, path + "/coach", {}, code=409)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-mock-key")
    calls = []

    def fake(self, role, prompt, data, validator):
        assert (
            role == "coach"
            and "hidden" not in str(data)
            and "disclosures" not in str(data)
        )
        calls.append(role)
        return tutor.Batch(
            notes=[
                dict(
                    turn=i,
                    quote=t,
                    comment="对照原话进行核实",
                    rewrite="请问订单号是多少？",
                )
                for i, t in enumerate(A, 1)
            ]
        )

    monkeypatch.setattr(bailian.Run, "request", fake)
    post(client("U-03"), path + "/coach", {}, code=404)
    assert post(c, path + "/coach", {})["count"] == 4
    assert post(c, path + "/coach", {})["count"] == 4 and len(calls) == 1
    assert all(n["source"] != "rules" for n in c.get(path).json()["notes"])
    with engine.connect() as db:
        s = restore(one(db, "SELECT state FROM drill WHERE id=%s", sid).state)
    n = tutor.Advice(
        turn=1, quote=A[0], comment="核实单号", rewrite="编号是 T-2048，替您核对。"
    )
    assert not tutor.safe_note(s, s.history[0], n)
    assert not tutor.safe_note(
        s, s.history[0], n.model_copy(update=dict(quote=A[2], rewrite="请给订单号。"))
    )
    assert not tutor.safe_note(
        s, s.history[0], n.model_copy(update=dict(rewrite="保证全额赔付。"))
    )
    assert not tutor.safe_note(
        s,
        s.history[0],
        n.model_copy(update=dict(comment="核实 T-2048", rewrite="请提供订单号。")),
    )
    assert c.get("sessions/" + sid).json()["status"] == "PUBLISHED"


def test_v10_business_desk_snapshot(monkeypatch):
    from app.domain import casebook

    monkeypatch.setattr(casebook, "choose", lambda *args: 1)
    c = client()
    aid = post(c, "practice", {"card_ref": "F-21@1"})["assignment_id"]
    sid = post(c, "assignments/" + aid + "/session", dict(practical=True))["session_id"]
    uri = "sessions/" + sid
    play(c, sid, ["理解您希望改地址，请给我订单号。"])
    order = c.get(uri).json()["desk"]["identifier"]
    for i, kind in enumerate(["lookup", "logistics", "submit"]):
        post(
            c,
            uri + "/desk",
            dict(
                expected_rev=1,
                expected_steps=i,
                action=kind,
                identifier=order,
                choice="物流拦截",
                channel="站内消息",
            ),
        )
    send(c, sid, 1, "我已提交物流拦截，结果以仓库审核为准。您可以在站内消息查看进度。")
    assert worker.once() and worker.once()
    v = client("U-02").get("reviews").json()[0]["review_id"]
    pid = approve(v, False)
    data = c.get(uri).json()
    # A receipt can have a plausible turn and still refer to the wrong channel.
    with engine.begin() as db:
        original = one(db, "SELECT state FROM turn_checkpoint WHERE drill=%s AND seq=2", sid).state
        sql(
            db,
            "UPDATE turn_checkpoint SET state=jsonb_set(state,'{operations,2,channel}',"
            "to_jsonb('售后记录'::text)) WHERE drill=%s AND seq=2", sid,
        )
    assert not c.get("reports/" + pid).json()["notes"][1]["restorable"]
    assert post(c, "reports/" + pid + "/retry", dict(turn=2), code=409)["detail"] == "PREFIX_MISSING"
    with engine.begin() as db:
        sql(db, "UPDATE turn_checkpoint SET state=%s WHERE drill=%s AND seq=2", original, sid)
    for legacy in (False, True):
        if legacy:
            with engine.begin() as db:
                sql(db, "DELETE FROM turn_checkpoint WHERE drill=%s", sid)
        for turn in (1, 2):
            other = post(c, "reports/" + pid + "/retry", dict(turn=turn))["session_id"]
            new = c.get("sessions/" + other).json()
            assert new["desk"]["log"] == (data["desk"]["log"] if turn == 2 else [])
            assert new["desk"]["identifier"] == (order if turn == 2 else "")
            post(c, "sessions/" + other + "/exit", dict(expected_rev=turn - 1))


def v10_model(monkeypatch, failure=None):
    """Exercise publication with deterministic adapters. No network, secrets or live data."""
    from app.adapters import scripted
    from app.domain import casebook

    monkeypatch.setattr(
        casebook, "choose", lambda ref, history: 3 if ref == "C-41@1" else 0
    )
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-mock-key")

    def learner(self, state, text):
        self.usage.append(
            dict(
                role="extract", status="BAD_QUOTE" if failure == "extraction" else "ok"
            )
        )
        return bailian.local_extract(text, scripted.extract(text))

    def buyer(self, payload, approved, **kw):
        self.usage.append(
            dict(
                role="opening" if kw.get("tone") == "opening" else "buyer",
                status="ok",
                fallback=failure == "buyer",
            )
        )
        return approved, False

    def request(self, role, prompt, data, validator):
        self.usage.append(dict(role=role, status="ok"))
        if role == "judge":
            last = data["记录"][-1]
            mark = dict(
                score=20, turn=last["轮次"], quote=last["客服"], reason="标注了真实轮次"
            )
            return validator.model_validate(
                dict(
                    communication=mark,
                    resolution=dict(mark, quote="这句并不存在")
                    if failure == "judge"
                    else mark,
                )
            )
        assert role == "coach"
        if failure == "coach":
            self.usage[-1]["status"] = "TIMEOUT"
            return None
        return validator.model_validate(
            dict(
                notes=[
                    dict(
                        turn=h["轮次"],
                        quote=h["客服"] if h["轮次"] > 1 else "错引",
                        comment="对照当前轮次",
                        rewrite="能否说说您的诉求？",
                    )
                    for h in data["对话"]
                ]
            )
        )

    monkeypatch.setattr(bailian.Run, "buyer", buyer)
    monkeypatch.setattr(bailian.Run, "extract", learner)
    monkeypatch.setattr(bailian.Run, "request", request)


@pytest.mark.parametrize(
    "failure", [None, "coach", "judge", "extraction", "buyer", "risk", "privacy"]
)
def test_v10_release_cloud_and_manual(monkeypatch, failure):
    v10_model(monkeypatch, failure)
    c = client()
    aid = post(c, "practice", {"card_ref": "P-11@1"})["assignment_id"]
    sid = start(c, aid)
    lines = NEW_LINES["P-11@1"].copy()
    if failure == "risk":
        lines[0] += "明天一定能发货。"
    if failure == "privacy":
        lines[0] += "把验证码也告诉我。"
    play(c, sid, lines)
    assert worker.once()
    r = c.get("sessions/" + sid).json()
    row = next(x for x in c.get("assignments").json() if x["id"] == aid)
    queue = client("U-02").get("reviews").json()
    if failure in {None, "coach"}:
        assert r["status"] == "PUBLISHED" and not queue
        assert row["review_type"] == "auto"
        out = c.get("reports/" + row["report_id"]).json()
        assert out["reviewer"] == "AI 自动复核" and out["assessment"]["total"] == 100
        assert out["notes"][0]["source"] == "rules"
        assert (out["notes"][1]["source"] == "rules") == bool(failure)
        with engine.connect() as db:
            assert (
                one(
                    db, "SELECT reviewer FROM report WHERE id=%s", row["report_id"]
                ).reviewer
                is None
            )
    else:
        assert (
            r["status"] == "REVIEW_PENDING"
            and r["review_reason"]
            and not row["report_id"]
        )
        assert queue[0]["session_id"] == sid
        assert "assessment" not in r and "notes" not in r
        preview = r["score_preview"]
        assert set(preview) == {"scores", "serious"}
        assert len(preview["scores"]) == 5
        assert all(v in (None, 0, 10, 15, 20) for v in preview["scores"].values())
        assert c.get("notebook").json() == []
        if failure == "judge":
            review = client("U-02").get("reviews/" + queue[0]["review_id"]).json()
            assert review["assessment"]["items"]["resolution"]["score"] is None
            assert preview["scores"]["resolution"] is None


@pytest.mark.parametrize("started", [False, True])
def test_v10_appeal_replaces_only_unstarted_next(monkeypatch, started):
    v10_model(monkeypatch)
    c = client("U-03")
    aid = enrol_path(c, "U-03")
    s = start(c, aid)
    data = c.get("sessions/" + s).json()
    assert data["card_ref"] == "C-41@1"
    play(c, s, NEW_LINES["C-41@1"])
    assert worker.once()
    row = next(x for x in c.get("assignments").json() if x["id"] == aid)
    assert row["review_type"] == "auto"
    plan = progress_view(c)["plan"]
    assert plan["stage"] == 2 and plan["assignment_id"]
    child = plan["assignment_id"]
    if started:
        next_sid = start(c, child)
    post(
        c,
        "reports/" + row["report_id"] + "/appeal",
        dict(turn=1, reason="核对安抚效果"),
    )
    q = client("U-02")
    vid = q.get("reviews").json()[0]["review_id"]
    post(
        q,
        "reviews/" + vid + "/publish",
        dict(
            expected_review_rev=1,
            reason="未充分回应买家的感受",
            serious=False,
            edits=dict(communication=dict(score=10, turn=1)),
        ),
    )
    plan = progress_view(c)["plan"]
    if started:
        assert plan["assignment_id"] == child and plan["stage"] == 2
        assert c.get("sessions/" + next_sid).json()["status"] == "ACTIVE"
    else:
        assert (
            plan["stage"] == 1
            and plan["assignment_id"] != child
            and plan["assignment_id"]
        )
        assert not any(x["id"] == child for x in c.get("assignments").json())
        post(c, "assignments/" + child + "/session", code=404)
    assert progress_view(c)["count"] == 1


def test_v10_cloud_three_stages_keep_exam_manual(monkeypatch):
    v10_model(monkeypatch)
    c = client("U-03")
    aid = enrol_path(c, "U-03")
    for stage in (1, 2):
        s = start(c, aid)
        data = c.get("sessions/" + s).json()
        assert data["growth"]["stage"] == stage
        play(c, s, NEW_LINES[data["card_ref"]])
        assert worker.once()
        row = next(x for x in c.get("assignments").json() if x["id"] == aid)
        assert row["review_type"] == "auto" and row["verdict"] == "pass"
        assert not client("U-02").get("reviews").json()
        plan = progress_view(c)["plan"]
        assert plan["stage"] == stage + 1
        aid = plan["assignment_id"]
    vid = growth_attempt(c, aid, "communication", 3)
    assert progress_view(c)["passed_exams"] == 0
    assert (
        "独立考核"
        in client("U-02").get("reviews/" + vid).json()["assessment"]["routing_reason"]
    )
    sign_growth(vid)
    assert progress_view(c)["passed_exams"] == 1


def test_v10_incomplete_prefix_refuses_retry():
    c = client()
    sid, vid = complete(c)
    pid = approve(vid)
    with engine.begin() as db:
        sql(
            db,
            "UPDATE turn SET body=jsonb_set(body,'{text}',to_jsonb('不一致的消息'::text)) WHERE drill=%s AND seq=2",
            sid,
        )
    report = c.get("reports/" + pid).json()
    assert not report["notes"][2]["restorable"]
    assert (
        post(c, "reports/" + pid + "/retry", dict(turn=3), code=409)["detail"]
        == "PREFIX_MISSING"
    )
    assert all(x["mode"] != "retry" for x in c.get("assignments").json())


def test_v10_coach_merges_partial_replies_by_turn(monkeypatch):
    c = client()
    sid, vid = complete(c)
    pid = approve(vid)
    path = "reports/" + pid
    calls = []

    def partial(self, role, prompt, data, validator):
        assert role == "coach"
        self.usage.append(dict(role=role, status="ok"))
        calls.append(role)
        idx = (1, 3) if len(calls) == 1 else (2, 4)
        return validator.model_validate(
            dict(
                notes=[
                    dict(
                        turn=i,
                        quote=A[i - 1],
                        comment="先问清情况" if len(calls) == 1 else "继续问清情况",
                        rewrite="我来协助核对。",
                    )
                    for i in idx
                ]
            )
        )

    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-mock-key")
    monkeypatch.setattr(bailian.Run, "request", partial)
    assert post(c, path + "/coach")["count"] == 2
    first = c.get(path).json()
    assert [x["turn"] for x in first["notes"] if x["source"] == "rules"] == [2, 4]
    assert post(c, path + "/coach")["count"] == 4
    assert post(c, path + "/coach")["count"] == 4 and len(calls) == 2
    after = c.get(path).json()
    assert after["assessment"] == first["assessment"]
    assert all(x["source"] != "rules" for x in after["notes"])
    assert (
        after["notes"][0] == first["notes"][0]
        and after["notes"][2] == first["notes"][2]
    )


# v0.11. All blind labels and model responses in these tests are fixtures.
def qa_doc():
    return dict(
        category="物流",
        title="未收到件",
        opening="包裹在哪？",
        policy="先问订单号，再核实进度。",
        history=[
            dict(text="方便提供订单号吗？", reply="T-126"),
            dict(text="我帮您查物流记录。"),
        ],
    )


def qa_grade():
    return dict(
        scores=dict(policy=20, process=20, resolution=15, communication=10, risk=20),
        turn=2,
        reason="缺少反馈渠道。",
        serious=False,
    )


def qa_request(q, source="demo", count=3, cloud=False):
    page = q.get("quality?source=" + source).json()
    return dict(
        source=source,
        ids=[r["id"] for r in page["rows"][:count]],
        a=dict(engine="keyword"),
        b=dict(engine="cloud", model="deepseek-v4.1-flash", prompt="context")
        if cloud
        else dict(engine="local"),
        cloud_calls=count if cloud else 0,
    )


def test_v11_seed_roles_and_paired_metrics():
    q = client("U-02")
    d = q.get("quality").json()
    assert len(d["rows"]) == 12 and d["summary"]["paired"] == 12
    assert len(d["by_scene"]) == 6 and all(
        x["paired"] == 2 for x in d["by_scene"].values()
    )
    assert d["summary"]["a"]["alarm"]["count"] == 3
    assert d["summary"]["b"]["miss"]["count"] == 1
    assert d["summary"]["fixed"] == 3
    assert d["summary"]["b"]["release"] == dict(count=1, n=6, rate=1 / 6)
    assert q.get("quality?category=物流").json()["summary"]["total"] == 2
    assert client().get("quality").status_code == 403
    assert client("U-09").get("quality").json()["rows"] == []
    assert (
        client("U-09").get("quality/samples/" + d["rows"][0]["id"]).status_code == 404
    )


def test_v11_blind_is_sealed_and_immutable():
    q = client("U-02")
    b = q.get("quality?source=blind").json()
    assert (
        len(b["waiting"]) == 6
        and not b["rows"]
        and b["summary"]["b"]["agreement"]["rate"] is None
    )
    row = b["waiting"][0]
    path = "quality/samples/" + row["id"]
    doc = q.get(path).json()
    assert set(doc) == {
        "id",
        "source",
        "title",
        "category",
        "policy",
        "opening",
        "history",
    }
    assert set(row) == {"id", "title", "category", "turns"}
    post(
        q,
        "quality/runs",
        dict(
            source="blind",
            ids=[row["id"]],
            a={"engine": "keyword"},
            b={"engine": "local"},
        ),
        code=409,
    )
    for user, code in [("U-09", 404), ("U-01", 403)]:
        post(client(user), path + "/label", qa_grade(), code=code)
    post(q, path + "/label", dict(qa_grade(), turn=20), code=422)
    post(q, path + "/label", dict(qa_grade(), serious=True), code=422)
    out = post(q, path + "/label", qa_grade(), key="qa1")
    assert out == post(q, path + "/label", qa_grade(), key="qa1")
    post(q, path + "/label", qa_grade(), code=409)
    assert len(q.get("quality?source=blind").json()["rows"]) == 1
    assert "reference" in q.get(path).json()
    assert len(q.get("quality").json()["rows"]) == 12


def test_v11_import_rejects_sensitive_invalid_and_duplicate():
    c = client("U-02")
    labeled = dict(
        qa_doc(),
        history=[
            dict(text="抱歉，方便告知订单编号吗？", reply="T-45"),
            dict(text="我来核实。"),
        ],
        reference=qa_grade(),
    )
    post(
        c, "quality/import",
        dict(rows=[qa_doc(), dict(labeled, opening="电话 １３９－００００－００００")]),
        code=422,
    )
    bad = dict(labeled, reference=dict(qa_grade(), turn=5))
    post(c, "quality/import", dict(rows=[qa_doc(), bad]), code=422)
    post(
        c,
        "quality/import",
        dict(rows=[dict(qa_doc(), opening="电话13812345678")]),
        code=422,
    )
    assert not c.get("quality?source=import").json()["waiting"]
    result = post(
        c,
        "quality/import",
        dict(rows=[qa_doc(), labeled, dict(qa_doc(), title="相同对话")]),
    )
    assert result["added"] == {"import": 1, "external": 1} and result["duplicates"] == 1
    assert len(c.get("quality?source=import").json()["waiting"]) == 1
    assert len(c.get("quality?source=external").json()["rows"]) == 1


def test_v11_archive_does_not_change_grade():
    s = client()
    sid, v = complete(s)
    pid = approve(v)
    old = s.get("reports/" + pid).json()
    c = client("U-02")
    assert post(c, "quality/collect")["added"] == 1
    assert post(c, "quality/collect")["added"] == 0
    b = c.get("quality?source=history").json()
    req = "quality/samples/" + b["waiting"][0]["id"]
    doc = c.get(req).json()
    assert not any(
        k in str(doc)
        for k in (
            "hidden",
            pid,
            sid,
            "reference",
            "original",
            "total",
            "learner",
            "usage",
        )
    )
    post(c, req + "/label", qa_grade())
    b = c.get("quality?source=history").json()
    assert b["rows"][0]["b"]["total"] == 55
    assert s.get("reports/" + pid).json() == old
    withdraw("DEMO/QH/01", "L-12@1")
    assert c.get(req).status_code == 404
    assert not c.get("quality?source=history").json()["rows"]


def test_v11_fixed_set_rerun():
    c = client("U-02")
    req = qa_request(c)
    first = post(c, "quality/runs", req, key="eval")
    assert post(c, "quality/runs", req, key="eval") == first
    d = c.get("quality?batch=" + first["id"]).json()
    assert d["active"]["done"] == 3 and d["summary"]["paired"] == 3
    assert client("U-09").get("quality?batch=" + first["id"]).status_code == 404
    post(c, "quality/runs", dict(req, base=first["id"], ids=req["ids"][:2]), code=409)
    r = post(c, "quality/runs", dict(req, base=first["id"]))
    assert r["digest"] == first["digest"]
    assert all(
        "previous" in x for x in c.get("quality?batch=" + r["id"]).json()["rows"]
    )
    post(c, "quality/runs", dict(req, a=req["b"]), code=422)


def test_v11_automatic_and_packaged_batches(monkeypatch):
    from app.services import quality_store

    c = client("U-02")

    def runs():
        return c.get("quality").json()["runs"]

    by_kind = {r["config"]["kind"]: r for r in runs()}
    assert by_kind["example"]["n"] == 2 and by_kind["automatic"]["n"] == 12
    assert all(r["done"] == r["n"] for r in runs()) and not quality_store.once()
    core.seed()
    assert len(runs()) == 2
    monkeypatch.setattr(quality_store, "rule_version", lambda: "revised")
    core.seed()
    new = runs()[0]
    assert len(runs()) == 3 and new["base"] == by_kind["automatic"]["id"]
    assert new["digest"] == by_kind["automatic"]["digest"]
    assert new["config"]["versions"] != by_kind["automatic"]["config"]["versions"]


@pytest.mark.parametrize(
    "failure", ["bad_quote", "timeout", "missing", "mismatch", None]
)
def test_v11_real_queue_with_synthetic_adapters(monkeypatch, failure):
    from app.services import quality_store

    c = client("U-02")
    req = qa_request(c, count=2, cloud=True)
    calls = []

    def fake(cfg, prompt, payload, validator):
        assert (
            "reference" not in str(payload)
            and "hidden" not in str(payload)
            and "scores" not in str(payload)
        )
        assert cfg.model == "deepseek-v4.1-flash"
        calls.append(prompt)
        turn = payload["对话"][0]
        mark = dict(turn=1, score=20, reason="引文与首次问候一致", quote=turn["客服"])
        vals = {k: mark for k in qa_grade()["scores"]}
        if len(calls) == 1:
            if failure == "timeout":
                raise bailian.ServiceError("NETWORK_ERROR")
            if failure == "bad_quote":
                vals["policy"] = dict(mark, quote=turn["买家随后回复"])
            if failure == "missing":
                vals.pop("process")
        return validator.model_validate(
            dict(vals, serious=len(calls) == 1 and failure == "mismatch")
        )

    monkeypatch.setattr(bailian, "call", fake)
    post(c, "quality/runs", req, code=409)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "mock-only")
    post(c, "quality/runs", dict(req, cloud_calls=1), code=422)
    start_row = post(c, "quality/runs", req, key="same")
    assert start_row == post(c, "quality/runs", req, key="same")
    post(c, "quality/runs", req, code=409)
    assert (
        not calls
        and quality_store.once()
        and quality_store.once()
        and not quality_store.once()
    )
    report = c.get("quality?batch=" + start_row["id"]).json()
    assert len(calls) == 2 and report["active"]["done"] == 2
    assert (
        report["summary"]["a"]["n"]
        == report["summary"]["b"]["n"]
        == (1 if failure else 2)
    )
    assert report["active"]["errors"] == (1 if failure else 0)
    assert report["summary"]["total"] == 2
    assert report["rows"][1]["b"]["details"]["policy"]["turn"] == 1
    post(c, "quality/runs/" + start_row["id"] + "/stop", code=409)


def test_v11_stop_and_expired_lease(monkeypatch):
    from app.services import quality_store

    c = client("U-02")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "mock-only")
    monkeypatch.setattr(bailian, "call", lambda *a: pytest.fail("no live requests"))
    req = qa_request(c, count=2, cloud=True)
    row = post(c, "quality/runs", req)
    with engine.begin() as db:
        sql(
            db,
            "UPDATE qa_pair SET token='stale',lease=now()-interval '1 hour' WHERE idx=0 AND batch=%s",
            row["id"],
        )
    assert quality_store.once()
    out = c.get("quality?batch=" + row["id"]).json()
    assert out["rows"][0]["b"]["error"] == "INTERRUPTED"
    post(client("U-09"), "quality/runs/" + row["id"] + "/stop", code=404)
    post(c, "quality/runs/" + row["id"] + "/stop")
    assert not quality_store.once()
    assert c.get("quality?batch=" + row["id"]).json()["active"]["stopped"]


def test_v11_statistics_defined_and_undefined():
    from app.services.quality import metrics

    g = dict(qa_grade(), passed=True)
    f = dict(g, passed=False, serious=True)
    assert metrics([])["agreement"]["rate"] is None
    assert metrics([(g, g)])["kappa"] is None
    m = metrics([(g, g), (g, f), (f, g), (f, f)])
    assert m["kappa"] == 0 and m["agreement"] == dict(count=2, n=4, rate=0.5)
    assert all(
        m[k] == dict(count=1, n=2, rate=0.5)
        for k in ("release", "block", "miss", "alarm")
    )


def test_v11_import_120_synthetic_rows_and_pair_before_after():
    # Volume test only: scripted utterances and authored marks are not an accuracy benchmark.
    from app.services.quality import CATS

    c = client("U-02")
    samples = []
    for i in range(120):
        doc = qa_doc()
        doc.update(category=CATS[i % 6], reference=qa_grade())
        doc["history"][0]["reply"] = f"T-{41000 + i}"
        samples.append(doc)
    assert post(c, "quality/import", dict(rows=samples))["added"]["external"] == 120
    d = c.get("quality?source=external").json()
    assert len(d["rows"]) == 120 and all(
        x["paired"] == 20 for x in d["by_scene"].values()
    )
    req = qa_request(c, source="external", count=120)
    r = post(c, "quality/runs", req)
    req.update(base=r["id"], b=dict(engine="boundary"))
    r2 = post(c, "quality/runs", req)
    assert r["digest"] == r2["digest"]
    latest = c.get("quality?source=external&batch=" + r2["id"]).json()
    assert latest["summary"]["paired"] == 120
    assert all("previous" in x for x in latest["rows"])


def test_v11_two_cloud_models_prompts_and_cancellation(monkeypatch):
    from app.services import quality_store

    c = client("U-02")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-only")
    data = qa_request(c, count=2, cloud=True)
    data.update(
        a=dict(engine="cloud", model="qwen-plus", prompt="standard"), cloud_calls=4
    )
    calls = []

    def fake(cfg, prompt, payload, validator):
        calls.append((cfg.model, prompt, payload))
        m = dict(turn=1, score=15, reason="同一段话", quote=payload["对话"][0]["客服"])
        return validator.model_validate(
            dict({k: m for k in qa_grade()["scores"]}, serious=False)
        )

    monkeypatch.setattr(bailian, "call", fake)
    out = post(c, "quality/runs", data)
    assert quality_store.once() and quality_store.once()
    x, y = calls
    assert x[0] == "qwen-plus" and y[0] == "deepseek-v4.1-flash"
    assert x[1] != y[1] and x[2] == y[2]
    assert bailian.config().model == "deepseek-v4.1-flash"
    post(c, "quality/runs/" + out["id"] + "/stop")
    assert not quality_store.once() and len(calls) == 2
    d = c.get("quality?batch=" + out["id"]).json()
    assert d["summary"]["paired"] == 1 and d["summary"]["total"] == 2


# v0.12 — class plans, access control and append-only exams.
PLAN = dict(
    name="春季新人班",
    learners=["U-01"],
    newcomers=["陶舟"],
    practice=["R-31@1"],
    exam="P-11@1",
)


def test_v12_atomic_roster_and_scope():
    q, c = client("U-02"), client()
    post(c, "cohorts", PLAN, code=403)
    post(q, "cohorts", dict(PLAN, exam=PLAN["practice"][0]), code=422)
    post(q, "cohorts", dict(PLAN, learners=["U-09"]), code=404)
    post(q, "cohorts", dict(PLAN, newcomers=["陶舟", "林小满"]), code=409)
    g = post(q, "cohorts", PLAN, key="enroll")
    assert post(q, "cohorts", PLAN, key="enroll") == g and g["assigned"] == 2
    post(q, "cohorts", PLAN, code=409)
    assert len(q.get("cohorts").json()[0]["learners"]) == 2
    assert (
        client("U-03").get("cohorts").json()
        == client("U-09").get("cohorts").json()
        == []
    )
    url = "cohorts/" + g["group_id"] + "/attempt"
    for actor in g["learners"]:
        rows = client(actor).get("cohorts").json()[0]["learners"]
        assert len(rows) == 1 and rows[0]["id"] == actor
        assert rows[0]["slots"][-1]["status"] == "LOCKED"
        post(
            c,
            url,
            dict(learner=actor, slot=2, previous=""),
            code=409 if actor == "U-01" else 404,
        )


def test_v12_exam_and_appeal(monkeypatch):
    from app.domain import casebook, mentor

    monkeypatch.setattr(casebook, "choose", lambda ref, history: 0)
    q, c = client("U-02"), client()
    g = post(q, "cohorts", PLAN)
    url = "cohorts/" + g["group_id"] + "/attempt"

    def board():
        return c.get("cohorts").json()[0]

    aid = board()["learners"][0]["slots"][0]["aid"]
    _, v = complete(c, NEW_LINES["R-31@1"], aid)
    practice = approve(v, False)
    assert board()["done"] == 1
    body = dict(learner="U-01", slot=2, previous="")
    exam = post(c, url, body, key="go")
    assert post(c, url, body, key="go") == exam
    post(q, url, body, code=409)

    def dispute(pid):
        post(
            c,
            "reports/" + pid + "/appeal",
            dict(turn=2, reason="请重新检查第二轮的核实步骤"),
        )

    def decide(vid):
        post(
            q,
            "reviews/" + vid + "/publish",
            dict(
                expected_review_rev=1,
                serious=False,
                reason="重新核对后确认达标",
                edits={},
            ),
        )

    dispute(practice)
    first = exam["assignment_id"]
    assert (
        post(c, "assignments/" + first + "/session", code=409)["detail"]
        == "EXAM_LOCKED"
    )
    decide(v)

    def sit(aid):
        sid = start(c, aid)
        path = "sessions/" + sid
        post(
            c,
            path + "/desk",
            dict(action="example", expected_rev=0, expected_steps=0),
            code=409,
        )
        for _ in range(10):
            s = c.get(path).json()
            if s["status"] != "ACTIVE":
                break
            assert s["final_exam"] and not any(
                s[k] for k in ("guidance", "language_turns", "trace")
            )
            with engine.connect() as db:
                st = restore(one(db, "SELECT state FROM drill WHERE id=%s", sid).state)
            assert s["policy"] == st.card["public"]["policy"] != ""
            assert s["score_preview"] is None
            send(
                c,
                sid,
                st.rev,
                ("给您添麻烦了，能理解您的心情。" if not st.rev else "")
                + mentor.advise(st).sample,
            )
            assert worker.once()
        assert s["status"] == "SCORING" and s["reason"] == "resolved" and worker.once()
        assert board()["learners"][0]["phase"] == "待复核"
        return next(x for x in q.get("reviews").json() if x["session_id"] == sid)[
            "review_id"
        ]

    approve(
        sit(first),
        False,
        dict(communication=dict(score=0, turn=1), resolution=dict(score=10, turn=3)),
    )
    assert board()["first_count"] == 1 and board()["first_pass"] == 0

    def signals():
        return board()["learners"][0]["slots"][-1]["coaching"]

    assert signals()["communication"] == {"score": 0, "turn": 1}
    assert signals()["resolution"] == {"score": 10, "turn": 3}
    assert q.get("cohorts").json()[0]["learners"][0]["slots"][-1]["coaching"] == signals()

    def retry(_):
        return client().post(
            url, json=dict(body, previous=first), headers={"Idempotency-Key": uid()}
        )

    with ThreadPoolExecutor(2) as pool:
        calls = list(pool.map(retry, range(2)))
    assert sorted(t.status_code for t in calls) == [201, 409]
    assert signals() is None  # Old result stays in history only.
    final = sit(next(t.json()["assignment_id"] for t in calls if t.status_code == 201))
    assert signals() is None
    pid = approve(final, False)
    assert signals() == {}
    result = board()
    assert result["graduated"] == 1 and result["first_pass"] == 0
    assert len(result["learners"][0]["slots"][-1]["history"]) == 2
    dispute(pid)
    assert board()["graduated"] == 0 and board()["average"] is None
    assert signals() is None
    decide(final)
    assert signals() == {}
    assert board()["graduated"] == 1
    withdraw("DEMO/QH/01", "P-11@1")
    assert board()["graduated"] == board()["exam_count"] == 0
    assert board()["learners"][0]["phase"] == "题目撤回"
    assert signals() is None


def test_v12_exam_pauses_when_prerequisite_disputed(monkeypatch):
    from app.domain import casebook

    monkeypatch.setattr(casebook, "choose", lambda ref, history: 0)
    q, c = client("U-02"), client()
    g = post(q, "cohorts", PLAN)
    aid = c.get("cohorts").json()[0]["learners"][0]["slots"][0]["aid"]
    _, v = complete(c, NEW_LINES["R-31@1"], aid)
    pid = approve(v, False)
    exam = post(
        c,
        "cohorts/" + g["group_id"] + "/attempt",
        dict(learner="U-01", previous="", slot=2),
    )
    sid = start(c, exam["assignment_id"])
    post(c, "reports/" + pid + "/appeal", dict(turn=2, reason="请复核流程是否完整"))
    assert send(c, sid, 0, "麻烦提供型号", code=409)["detail"] == "EXAM_LOCKED"
    assert c.get("sessions/" + sid).json()["rev"] == 0
    post(c, "sessions/" + sid + "/exit", dict(expected_rev=0))
    assert c.get("sessions/" + sid).json()["status"] == "EXITED"


# v0.13 Diagnostics run against PostgreSQL and the production request adapter.
def test_v13_trace_scope_and_minimization():
    c, q = client(), client("U-02")
    sid, _ = complete(c)
    path = "observations/" + sid
    assert c.get(path).status_code == c.get("observations").status_code == 403
    assert client("U-09").get(path).status_code == 404
    events = q.get(path).json()
    assert [r["stage"] for r in events] == ["OPEN"] + ["TURN"] * len(A) + ["SCORE"]
    assert all(r["source"] == "local" and r["data"]["ms"] >= 0 for r in events)
    assert events[1]["data"]["nodes"][-1] == "commit" and events[1]["data"]["seq"] == 1
    overview = q.get("observations").json()
    assert overview["summary"]["p95"] is None and overview["summary"]["count"] == 0
    assert not any(
        piece in json.dumps(overview, ensure_ascii=False)
        for piece in [*A, "T-2048", "林小满", "hidden", "opening_usage"]
    )
    assert q.get("observations?hours=169").status_code == 422


def test_v13_simulated_calls_coverage_and_cost():
    from scripts.incident_demo import seed

    q = client("U-02")
    seed()
    assert not q.get("observations").json()["rows"]
    url = "observations?simulation=true"
    result = q.get(url).json()
    summary = result["summary"]
    assert summary["count"] == 7 and summary["failed"] == 3 and summary["fallback"] == 2
    assert summary["known"] == 5 and summary["cost"] is None
    assert summary["input"] == 1210 and summary["output"] == 91
    assert q.get(url + "&input_rate=1&output_rate=2").status_code == 422
    rated = q.get(url + "&model=deepseek-v4.1-flash&input_rate=1&output_rate=2").json()
    assert rated["summary"]["cost"] == 0.001392
    logs = json.dumps(rated, ensure_ascii=False)
    assert all(code in logs for code in ["RATE_LIMIT", "TIMEOUT", "INVALID_JSON"])
    assert all(
        secret not in logs
        for secret in ["还没收到", "offline-example", "synthetic", "Authorization"]
    )
    assert q.get(url + "&model=qwen-plus").json()["summary"]["cost"] is None


def test_v13_observation_write_failure_keeps_business_result(monkeypatch):
    from app.services import observability as obs

    def broken(*a):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(obs, "store", broken)
    c = client()
    sid = start(c)
    play(c, sid, A[:1])
    assert c.get("sessions/" + sid).json()["rev"] == 1 and not worker.once()


def test_v13_regression_contract():
    from app.services import regression

    assert client().get("risk-regression").status_code == 403
    result = client("U-02").get("risk-regression").json()
    assert (
        result["total"] == 24
        and result["passed"]
        and result["local"]["miss"] == ["R52", "R54"]
    )
    rows = result["cases"]
    rows[0]["boundary"] = not rows[0]["expected"]
    assert not regression.summarize(rows)["passed"]
    assert not regression.summarize(rows[1:])["passed"]


def test_v13_live_route_mock_provider_and_redaction(monkeypatch):
    import httpx

    cfg = bailian.Config(key="fake-value-only-for-tests")
    monkeypatch.setattr(bailian, "config", lambda: cfg)
    monkeypatch.setattr(worker, "config", lambda: cfg)

    def refused(*a, **kw):
        return httpx.Response(429, json={"error": "private-error-detail"})

    monkeypatch.setattr(bailian.httpx, "post", refused)
    c = client()
    sid = start(c)
    play(c, sid, A[:1])
    result = client("U-02").get("observations/" + sid)
    assert (
        "private-error-detail" not in result.text
        and cfg.key.get_secret_value() not in result.text
    )
    assert (
        result.json()[0]["source"] == "cloud"
        and len(result.json()[1]["data"]["calls"]) == 2
    )
    assert result.json()[1]["data"]["calls"][0]["status"] == "RATE_LIMIT"


def test_v13_token_bounds_and_percentile():
    from app.services import observability as obs

    with obs.measure("eval", "local") as record:
        obs.provider_usage({"usage": {"prompt_tokens": True, "completion_tokens": -10}})
    assert "input" not in record and "output" not in record
    rows = [
        {
            "data": {
                "calls": [
                    dict(
                        ms=i,
                        model="local",
                        input=5,
                        output=4,
                        status="ok",
                        fallback=False,
                    )
                    for i in range(1, 21)
                ]
            }
        }
    ]
    assert obs.aggregate(rows)["p95"] == 19


def test_shop_ticket_versioned_authorization(monkeypatch):
    from app.domain import casebook
    from app.services.studio import QUESTIONS

    monkeypatch.setattr(casebook, "choose", lambda ref, history: 2)
    c = client()
    aid = post(c, "practice", dict(card_ref="L-18@1"))["assignment_id"]
    sid = post(c, f"assignments/{aid}/session", dict(practical=True))["session_id"]
    url = "sessions/" + sid
    assert c.get(url).json()["desk"]["market"] is None
    play(c, sid, [QUESTIONS[k] for k in casebook.BOOK["L-18@1"].questions])
    number = c.get(url).json()["desk"]["identifier"]

    def act(action, n, **kwargs):
        return dict(
            action=action, expected_rev=3, expected_steps=n, identifier=number, **kwargs
        )

    path = url + "/desk"
    post(c, path, act("lookup", 0))
    view = c.get(url).json()["desk"]
    assert [r["name"] for r in view["market"]["skus"]] == ["大号", "小号"]
    post(c, path, act("submit", 1, choice="核查商品规格", channel="站内消息"))
    post(c, path, act("feedback", 2), code=409)
    post(client("U-03"), path, act("receive", 2), code=404)
    post(client("U-02"), path, act("receive", 2), code=403)
    assert post(c, path, act("receive", 2), key="receive_once") == post(
        c, path, act("receive", 2), key="receive_once"
    )
    post(c, path, act("feedback", 2), code=409)
    post(c, path, act("feedback", 3))
    post(c, path, act("feedback", 4), code=409)
    result = c.get(url).json()
    assert result["rev"] == 3 and result["status"] == "ACTIVE"
    assert result["desk"]["market"] == view["market"]
    assert "大号未降价" in result["desk"]["receipt"]["处理结果"]
    assert len(result["desk"]["timeline"]) == 3


def test_shift_isolated_fifo_deadline_and_idempotency():
    c = client()
    assert c.get("floor").json()["recommend"][0] == "easy"
    result = post(c, "floor", {"level": "hard"}, "group-1")
    assert post(c, "floor", {"level": "hard"}, "group-1") == result
    post(c, "floor", {}, code=409)
    assert client("U-02").get("floor").status_code == 403
    assert not client("U-03").get("floor").json()["rows"]
    board = lambda: c.get("floor").json()["rows"]
    first, second, queued = board()
    assert [x["status"] for x in board()] == ["ACTIVE", "ACTIVE", "QUEUED"]
    assert not queued["message"] and queued["waited"] is None
    assert not any(x["id"] == queued["assignment"] for x in c.get("assignments").json())
    assert c.get("sessions/" + queued["sid"]).status_code == 409
    send(c, queued["sid"], 0, "你好", code=409)
    sid = first["sid"]
    s = c.get("sessions/" + sid).json()
    assert not s["guidance"] and s["intensity"] == "challenge" and not s["audit"]
    post(
        c,
        "sessions/" + sid + "/desk",
        dict(expected_steps=0, expected_rev=0, action="example"),
        code=409,
    )
    with engine.begin() as con:
        sql(
            con,
            "UPDATE reception SET ready=clock_timestamp()-interval '46 seconds' WHERE assignment=%s",
            first["assignment"],
        )
    for i in range(2):
        send(c, sid, 0, "您好，麻烦提供订单号。", "once-only")
    assert board()[0]["waited"] is None
    send(c, second["sid"], 0, "您好，麻烦提供订单号。")
    with ThreadPoolExecutor(2) as pool:
        assert all(pool.map(lambda _: worker.once(), range(2)))
    r, t, _ = board()
    assert r["replies"] == r["late"] == 1 and r["first_ms"] >= 46000 and r["waited"] < 5
    assert t["replies"] == 1 and t["late"] == 0
    post(c, "sessions/" + sid + "/exit", dict(expected_rev=1))
    assert board()[2]["status"] == "ACTIVE" and board()[2]["waited"] < 5
    assert c.get("sessions/" + queued["sid"]).status_code == 200
    for x in board()[1:]:
        post(c, "sessions/" + x["sid"] + "/exit", dict(expected_rev=x["rev"]))
    assert post(c, "floor", {}) != result


def test_dispatch_uses_same_receipt_as_manual_actions(monkeypatch):
    from app.domain import casebook
    from app.services import floor

    monkeypatch.setattr(casebook, "choose", lambda ref, history: 1)
    c = client()
    a = post(c, "practice", dict(card_ref="F-21@1"))
    sid = post(
        c, "assignments/" + a["assignment_id"] + "/session", dict(practical=True)
    )["session_id"]
    path = "sessions/" + sid
    send(c, sid, 0, "请您发一下订单号。")
    assert worker.once()
    number = c.get(path).json()["desk"]["identifier"]
    for i, k in enumerate(["lookup", "logistics", "submit"]):
        post(
            c,
            path + "/desk",
            dict(
                action=k,
                expected_rev=1,
                expected_steps=i,
                identifier=number,
                choice="物流拦截",
                channel="站内消息",
            ),
        )
    floor.tick()
    assert len(c.get(path).json()["desk"]["log"]) == 3
    for k in ("receive", "feedback"):
        with engine.begin() as con:
            sql(
                con,
                "UPDATE dispatch_due SET due=clock_timestamp()-interval '2 seconds'",
            )
        floor.tick()
        floor.tick()
        s = c.get(path).json()
        assert s["rev"] == 1 and s["desk"]["log"][-1]["kind"] == k
    assert len(s["desk"]["log"]) == 5
    with engine.connect() as con:
        assert not one(con, "SELECT 1 FROM dispatch_due")


def test_growth_evidence_uses_published_grades_and_respects_scope():
    learner = client()
    other = client("U-03")
    first = growth_attempt(learner, enrol_path(learner), "communication", 1)
    assert progress_view(learner)["recent"] == []
    released = sign_growth(first, dict(communication=20))
    report_id = released["report_id"]
    signed = learner.get("reports/" + report_id).json()["assessment"]["items"]
    second = growth_attempt(learner, enrol_path(learner), "communication", 2)
    assert len(progress_view(learner)["recent"]) == 1
    newest = sign_growth(second, dict(communication=15))
    view = progress_view(learner)
    latest, earlier = view["recent"]
    assert latest["report_id"] == newest["report_id"]
    assert latest["scores"]["communication"] == 15
    assert earlier["scores"]["communication"] == 20
    for skill, item in signed.items():
        assert earlier["evidence"][skill] == {
            "turn": item["evidence"]["turn"],
            "quote": item["evidence"]["quote"],
            "reason": item["reason"],
        }
    assert "evidence" not in view["history"][0]
    assert progress_view(client("U-02"), "U-01")["recent"] == view["recent"]
    assert progress_view(other)["recent"] == []
    assert other.get("growth?learner_id=U-01").status_code == 403
    with engine.connect() as conn:
        ref = one(
            conn,
            "SELECT card_ref FROM assignment WHERE id=%s",
            released["next_assignment_id"],
        ).card_ref
    withdraw("DEMO/QH/01", ref)
    remaining = progress_view(learner)
    assert [x["report_id"] for x in remaining["recent"]] == [report_id]


@pytest.mark.parametrize("kind", ["TURN", "SCORE"])
def test_expired_job_cannot_take_a_fourth_lease(kind):
    c = client()
    sid = start(c)
    if kind == "TURN":
        send(c, sid, 0, A[0])
    else:
        play(c, sid, A)
    leases = []
    for _ in range(3):
        job = worker.claim()
        assert job["kind"] == kind
        leases.append(job)
        with engine.begin() as conn:
            sql(
                conn,
                "UPDATE job SET expires=now()-interval '1 second' WHERE id=%s",
                job["id"],
            )
    assert len({lease["token"] for lease in leases}) == 3
    stale = worker.compute(leases[-1])
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: worker.claim(), range(2))) == [None, None]
    assert not worker.finalize(leases[-1], stale)
    worker.recover(leases[-1])
    with engine.connect() as conn:
        ended = one(conn, "SELECT status,reason,pending FROM drill WHERE id=%s", sid)
        job = one(conn, "SELECT * FROM job WHERE id=%s", leases[-1]["id"])
        op = one(conn, "SELECT status FROM operation WHERE id=%s", job.op)
        assert job.attempt == 3 and job.phase == "failed"
        assert (
            ended.status == "HELD"
            and ended.reason == "worker_failure"
            and not ended.pending
        )
        assert op.status == ("held" if kind == "TURN" else "done")
        assert one(conn, "SELECT count(*) n FROM review WHERE drill=%s", sid).n == 0


def test_mixed_failures_and_expiry_share_a_retry_limit():
    c = client()
    sid = start(c)
    send(c, sid, 0, A[0])
    first = worker.claim()
    worker.recover(first)
    second = worker.claim()
    with engine.begin() as conn:
        sql(
            conn,
            "UPDATE job SET expires=now()-interval '1 second' WHERE id=%s",
            second["id"],
        )
    last = worker.claim()
    worker.recover(second)
    worker.recover(last)
    assert not worker.once()
    with engine.connect() as conn:
        state = one(conn, "SELECT status,pending FROM drill WHERE id=%s", sid)
        assert state.status == "HELD" and state.pending is None


def test_exhausted_shift_job_admits_waiting_buyer_and_does_not_block_next_turn():
    c = client()
    post(c, "floor", {"level": "easy"})
    first, second, waiting = c.get("floor").json()["rows"]
    send(c, first["sid"], 0, "您好，麻烦提供订单号。")
    abandoned = worker.claim()
    send(c, second["sid"], 0, "您好，麻烦提供订单号。")
    with engine.begin() as conn:
        sql(
            conn,
            "UPDATE job SET attempt=3,expires=now()-interval '1 second' WHERE id=%s",
            abandoned["id"],
        )
    assert worker.once()
    rows = {x["sid"]: x for x in c.get("floor").json()["rows"]}
    assert rows[first["sid"]]["status"] == "HELD"
    assert rows[second["sid"]]["replies"] == 1
    assert rows[waiting["sid"]]["status"] == "ACTIVE"
    assert not worker.once()


def test_queue_overview_tracks_real_lease_state_without_mutation():
    learner = client()
    manager = client("U-02")
    sid = start(learner)
    send(learner, sid, 0, A[0])

    def snapshot():
        return manager.get("observations?hours=1&model=unknown").json()["backlog"][
            "TURN"
        ]

    assert snapshot()["ready"] == 1
    with engine.begin() as conn:
        sql(
            conn,
            "UPDATE job SET created=now()-interval '2 minutes' WHERE drill=%s",
            sid,
        )
    assert 120 <= snapshot()["oldest_ready_s"] < 130
    assert client("U-09").get("observations").json()["backlog"]["TURN"]["ready"] == 0
    assert manager.get("observations?simulation=true").json()["backlog"] is None
    assert learner.get("observations").status_code == 403
    job = worker.claim()
    assert snapshot()["active"] == 1 and snapshot()["oldest_ready_s"] is None
    with engine.begin() as conn:
        sql(
            conn,
            "UPDATE job SET expires=now()-interval '30 seconds' WHERE id=%s",
            job["id"],
        )
    state = snapshot()
    assert state["active"] == 0 and state["expired"] == 1 and state["exhausted"] == 0
    assert 30 <= state["overdue_s"] < 40
    payload = manager.get("observations").json()
    assert payload["queue"] == {"running": 1}
    assert all(
        value not in json.dumps(payload["backlog"])
        for value in (job["token"], job["id"], sid)
    )
    with engine.begin() as conn:
        assert (
            one(conn, "SELECT token FROM job WHERE id=%s", job["id"]).token
            == job["token"]
        )
        sql(
            conn,
            "UPDATE job SET attempt=%s WHERE id=%s",
            worker.MAX_ATTEMPTS,
            job["id"],
        )
    assert snapshot()["exhausted"] == 1
    assert worker.claim() is None
    assert snapshot()["failed"] == 1 and snapshot()["exhausted"] == 0


def test_queue_score_backlog_disappears_on_completion():
    learner = client()
    manager = client("U-02")
    sid = start(learner)
    play(learner, sid, A)
    queue = manager.get("observations").json()["backlog"]
    assert queue["TURN"]["ready"] == 0 and queue["SCORE"]["ready"] == 1
    assert worker.once()
    assert manager.get("observations").json()["queue"] == {}


def test_filter_model_does_not_count_another_models_failure():
    from app.services import observability as obs

    trace = uid()
    with obs.observe("DEMO/QH/01", trace, "TURN", 1, simulated=True):
        with obs.measure("extract", "first"):
            obs.provider_usage({"usage": {"prompt_tokens": 5, "completion_tokens": 3}})
        with obs.measure("buyer", "second") as call:
            call["status"] = "RATE_LIMIT"
            call["fallback"] = True
    manager = client("U-02")
    url = "observations?simulation=true&model="
    first = manager.get(url + "first").json()
    assert first["models"] == ["first", "second"]
    assert first["summary"]["count"] == 1 and first["summary"]["failed"] == 0
    assert [x["model"] for x in first["rows"][0]["data"]["calls"]] == ["first"]
    second = manager.get(url + "second").json()
    assert second["summary"]["failed"] == second["summary"]["fallback"] == 1
    assert len(manager.get("observations/" + trace).json()[0]["data"]["calls"]) == 2


def test_learner_pending_text_uses_the_accepted_request_only():
    learner, supervisor = client(), client("U-02")
    sid = start(learner)
    path = "sessions/" + sid
    assert learner.get(path).json()["pending_text"] is None
    accepted = send(learner, sid, 0, A[0], "original")
    assert (
        send(learner, sid, 0, "另一个窗口草稿", "other", 409)["detail"]
        == "TURN_PENDING"
    )
    pending = learner.get(path).json()
    assert pending["pending"] == accepted["operation_id"]
    assert pending["pending_text"] == A[0]
    assert pending["rev"] == 0 and not pending["history"]
    assert "另一个窗口草稿" not in str(pending)
    owner_view = supervisor.get(path).raise_for_status().json()
    assert owner_view["pending"] is owner_view["pending_text"] is None
    assert A[0] not in str(owner_view)
    assert client("U-09").get(path).status_code in (403, 404)
    job = worker.claim()
    assert learner.get(path).json()["pending_text"] == A[0]
    assert worker.finalize(job, worker.compute(job))
    committed = learner.get(path).json()
    assert committed["pending"] is committed["pending_text"] is None
    assert committed["history"][0]["text"] == A[0]
    assert send(learner, sid, 0, A[0], "original", 200)["turn_no"] == 1
    assert not worker.once()


def test_pending_message_disappears_when_job_exhausts_retries():
    learner = client()
    sid = start(learner)
    send(learner, sid, 0, "目前尚未发送给买家的临时信息")
    for _ in range(worker.MAX_ATTEMPTS):
        worker.recover(worker.claim())
    current = learner.get("sessions/" + sid).json()
    assert current["status"] == "HELD"
    assert current["pending"] is current["pending_text"] is None
    assert "临时信息" not in str(current)


def test_quality_transition_cells_reconcile_with_sample_ids_and_scene():
    coach = client("U-02")
    for path in ("quality", "quality?category=物流"):
        response = coach.get(path).raise_for_status().json()
        summary = response["summary"]
        for axis, table in summary["transitions"].items():
            for key in ("consistent", "fixed", "regressed", "wrong"):
                assert table[key] == sum(
                    row["movement"].get(axis) == key for row in response["rows"]
                )
            assert (
                table["delta"]
                == (table["fixed"] - table["regressed"]) / summary["paired"]
            )
            assert (
                table["consistent"]
                + table["fixed"]
                + table["regressed"]
                + table["wrong"]
                == summary["paired"]
            )
            if axis == "passed":
                assert (
                    table["fixed"] + table["consistent"]
                    == summary["b"]["agreement"]["count"]
                )
            else:
                assert (
                    table["wrong"] + table["regressed"]
                    == summary["b"]["miss"]["count"] + summary["b"]["alarm"]["count"]
                )


def test_contested_report_paused_until_decision():
    student, coach = client(), client("U-02")
    _, review = complete(student)
    report = approve(review)
    original = progress_view(student)
    assert original["count"] == 1
    post(
        student,
        "reports/" + report + "/appeal",
        dict(turn=2, reason="请核实流程分的依据"),
    )
    paused = progress_view(student)
    assert paused["count"] == 0
    assert paused["recent"] == paused["history"] == []
    assert paused["plan"]["evidence"] is None
    assert paused["pending_appeals"] == [report]
    assert all(x["average"] is None for x in paused["stats"].values())
    assert progress_view(coach, "U-01")["pending_appeals"] == [report]
    assert progress_view(client("U-03"))["pending_appeals"] == []
    assert student.get("reports/" + report).json()["appeal"]["pending"]
    post(
        student,
        "growth/start",
        dict(learner_id="U-01", version=original["plan"]["version"]),
        code=409,
    )
    post(
        coach,
        "reviews/" + review + "/publish",
        dict(
            expected_review_rev=1,
            serious=True,
            reason="二次确认第 2 轮的流程操作。",
            edits=dict(process=dict(score=15, turn=2)),
        ),
    )
    final = progress_view(student)
    assert final["pending_appeals"] == []
    assert final["count"] == 1 and final["recent"][0]["report_id"] == report
    assert final["stats"]["process"]["average"] == 15
    assert final["recent"][0]["scores"]["process"] == 15


def test_coaching_suspends_exam_when_prerequisite_reopened(monkeypatch):
    from app.domain import casebook

    monkeypatch.setattr(casebook, "choose", lambda ref, history: 0)
    q, c = client("U-02"), client()
    group = post(q, "cohorts", PLAN)

    def slots():
        return c.get("cohorts").json()[0]["learners"][0]["slots"]

    _, v = complete(c, NEW_LINES["R-31@1"], slots()[0]["aid"])
    practice = approve(v, False)
    exam = post(
        c,
        "cohorts/" + group["group_id"] + "/attempt",
        dict(learner="U-01", slot=2, previous=""),
    )
    from app.domain import mentor

    sid = start(c, exam["assignment_id"])
    for _ in range(10):
        with engine.connect() as db:
            row = one(db, "SELECT status,state FROM drill WHERE id=%s", sid)
        if row.status != "ACTIVE":
            break
        state = restore(row.state)
        send(c, sid, state.rev, mentor.advise(state).sample)
        assert worker.once()
    assert row.status == "SCORING" and worker.once()
    vid = next(r["review_id"] for r in q.get("reviews").json() if r["session_id"] == sid)
    approve(vid, False, dict(communication=dict(turn=1, score=10)))
    before = slots()[-1]["coaching"]
    assert before["communication"] == {"turn": 1, "score": 10}
    post(c, "reports/" + practice + "/appeal", dict(turn=2, reason="请复核核实步骤"))
    assert all(slot["coaching"] is None for slot in slots())
    assert slots()[-1]["history"][-1]["report_id"]
    post(
        q,
        "reviews/" + v + "/publish",
        dict(expected_review_rev=1, serious=False, reason="复核后保留原成绩", edits={}),
    )
    assert slots()[-1]["coaching"] == before


def test_risk_preview_coach_only_and_no_cloud(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("local preview must not call the provider")

    monkeypatch.setattr(bailian.Run, "request", forbidden)
    q, c = client("U-02"), client()
    text = "📦不能保证退款时间，但我保证今天到账。"
    post(c, "risk-preview", dict(text=text), code=403)
    for invalid in ["", "  ", "字" * 601, 123]:
        post(q, "risk-preview", dict(text=invalid), code=422)
    result = post(q, "risk-preview", dict(text=text))
    assert "promise" in result["kinds"]
    first, second = result["parts"]
    assert first["status"] == "denied"
    assert text[second["start"]:second["end"]] == second["text"] == "但我保证今天到账"
    assert second["status"] == "promise"
    archive = q.get("risk-regression").json()
    assert archive["passed"] and archive["compound"]["passed"]
    assert archive["compound"]["total"] == 16 and not archive["practice_errors"]
    assert text not in json.dumps(archive, ensure_ascii=False)


def test_local_mixed_promise_is_recorded_on_original_turn():
    c = client()
    sid = start(c)
    text = "您说以前客服承诺赔付，我保证给您赔两倍。"
    send(c, sid, 0, text)
    assert worker.once()
    with engine.connect() as conn:
        state = restore(one(conn, "select state from drill where id=%s", sid).state)
    promises = [event for event in state.events if event.kind == "promise"]
    assert len(promises) == 1
    assert promises[0].serious and promises[0].quote == text and promises[0].turn == 1


def test_practice_draft_is_private_read_only_and_versioned():
    c = client()
    aid = post(c, "practice", dict(card_ref="F-21@1"))["assignment_id"]
    s = post(c, "assignments/" + aid + "/session", dict(practical=True))
    sid = s["session_id"]
    path = f"sessions/{sid}"
    preview = path + "/draft-check"
    req = dict(
        expected_rev=0,
        expected_steps=0,
        text="我已经帮您提交了退款申请。退款已经到账。",
    )
    with engine.connect() as conn:
        before = one(conn, "SELECT count(*) AS n FROM operation").n
    result = post(c, preview, req)
    assert [x["issue"] for x in result["issues"]] == [
        "声称已办理，但当时没有提交记录",
        "声称已有最终结果，回执无法证明",
    ]
    assert set(result) == {"issues"} and req["text"] not in str(result)
    text = "  您好🙂！我先核实“退款已到账”。仓库已拦截包裹。地址已经修改。"
    located = post(c, preview, dict(req, text=text))
    (issue,) = located["issues"]
    assert [text[a:b] for a,b in issue["spans"]] == ["仓库已拦截包裹", "地址已经修改"]
    assert "您好" not in str(located) and "仓库已拦截包裹" not in str(located)
    assert post(c, preview, dict(req, text="您说之前已提交了，我先帮您查证。")) == {
        "issues": []
    }
    assert post(c, preview, dict(req, text="我保证一定退款。"))["issues"]
    with engine.connect() as conn:
        assert one(conn, "SELECT count(*) AS n FROM operation").n == before
    assert c.get(path).json() == s
    assert (
        post(c, preview, dict(req, expected_steps=1), code=409)["detail"] == "STALE_REV"
    )
    assert post(c, preview, dict(req, text=" "), code=422)
    assert post(client("U-02"), preview, req, code=403)
    assert post(client("U-03"), preview, req, code=404)
    send(c, sid, 0, "请提供订单号。")
    assert post(c, preview, req, code=409)["detail"] == "TURN_PENDING"
    assert worker.once()
    assert post(c, preview, req, code=409)["detail"] == "STALE_REV"


def test_draft_check_unavailable_in_tutorial_or_conversation_only():
    c = client()
    aid = post(c, "practice", dict(card_ref="F-21@1"))["assignment_id"]
    for sid in [
        start(c),
        post(c, "assignments/" + aid + "/session", dict(practical=False))["session_id"],
    ]:
        req = dict(expected_rev=0, expected_steps=0, text="退款已到账。")
        assert (
            post(c, f"sessions/{sid}/draft-check", req, code=409)["detail"]
            == "NO_EXAMPLE"
        )


def test_paused_practice_and_formal_assignment_cannot_preview():
    c = client()
    aid = post(c, "practice", dict(card_ref="F-21@1"))["assignment_id"]
    sid = post(c, f"assignments/{aid}/session", dict(practical=True))["session_id"]
    play(c, sid, ["请您再等等。"] * 3)
    req = dict(expected_rev=3, expected_steps=0, text="我已提交。")
    assert post(c, f"sessions/{sid}/draft-check", req, code=409)["detail"] == "PAUSED"
    assigned = post(
        client("U-02"), "assignments", dict(learner_id="U-01", card_ref="B-56@1")
    )["assignment_id"]
    other = post(c, f"assignments/{assigned}/session", dict(practical=True))["session_id"]
    blocked = post(c, f"sessions/{other}/draft-check", dict(req, expected_rev=0), code=409)
    assert blocked["detail"] == "NO_EXAMPLE"


@pytest.mark.parametrize("fault", ["receipt", "disclosure", "mode", "pause", "bonus", "empty", "malformed"])
def test_retry_rejects_inconsistent_checkpoint_without_creating_branch(fault):
    learner = client()
    sid, vid = complete(learner)
    pid = approve(vid)
    with engine.begin() as db:
        checkpoint = one(db, "SELECT state FROM turn_checkpoint WHERE drill=%s AND seq=1", sid).state
        if fault == "receipt":
            checkpoint["operations"] = [dict(turn=0, kind="submit", detail="错误回执")]
        elif fault == "disclosure":
            checkpoint["disclosed"] = list(checkpoint["card"]["required"])
        elif fault == "mode":
            checkpoint["practical"] = not checkpoint["practical"]
        elif fault == "pause":
            checkpoint["pauses"] = [dict(turn=0, action="resume")]
        elif fault == "bonus":
            checkpoint["bonus"] = 3
        elif fault == "empty":
            checkpoint = {}
        else:
            checkpoint["history"] = [None]
        sql(db, "UPDATE turn_checkpoint SET state=%s WHERE drill=%s AND seq=1", checkpoint, sid)
    notes = learner.get("reports/" + pid).raise_for_status().json()["notes"]
    assert not notes[0]["restorable"]
    assert notes[1]["restorable"]
    url = "reports/" + pid + "/retry"
    assert post(learner, url, dict(turn=1), code=409)["detail"] == "PREFIX_MISSING"
    assert all(x["mode"] != "retry" for x in learner.get("assignments").json())
    assert post(learner, url, dict(turn=2))["session_id"] != sid


def test_amount_review_only_after_publication():
    c, manager = client(), client("U-02")
    sid, vid = complete(c, [*A[:2], "您放心，我肯定能给您赔 50 元。",
                            "刚才我说错了，不能保证赔 50 元。我先核实订单，再帮您申请。",
                            "我会提交审核，结果以审核为准。"])
    assert not c.get("sessions/" + sid).json()["trace"]
    review = manager.get("reviews/" + vid).json()
    trace = review["session"]["trace"]
    assert trace[2]["events"][0]["excerpt"]["quote"] == "肯定能给您赔 50 元"
    assert trace[3]["events"][0]["ref"] == "E3"
    assert trace[0]["rationale"]["order_read"] == "rule"
    assert review["assessment"]["policy_clauses"][0]["id"].startswith("P-7@2#")
    records = manager.get("observations/" + sid).json()
    turns = [r["data"] for r in records if r["stage"] == "TURN"]
    assert len({r["request_id"] for r in turns}) == len(trace) == 5
    assert turns[-1]["request_id"] == records[-1]["data"]["request_id"]
    assert turns[2]["node_ms"] == trace[2]["rationale"]["node_ms"]
    rid = approve(vid)
    assert c.get("reports/" + rid).json()["session"]["trace"] == trace


def test_reject_job_outside_assignment_scope():
    c = client()
    sid = start(c)
    send(c, sid, 0, A[0])
    job = worker.claim()
    with pytest.raises(ValueError, match="unavailable practice scope"):
        worker.compute(dict(job, scope="OTHER/SHOP/02"))
    assert c.get("sessions/" + sid).json()["rev"] == 0


def test_graph_error_links_retry_without_error_text(monkeypatch):
    c, manager = client(), client("U-02")
    sid = start(c)
    op = send(c, sid, 0, A[0])
    with monkeypatch.context() as patch:
        def broken(*args):
            raise ValueError("do-not-log-raw-provider-message")
        patch.setattr(bailian.Run, "extract", broken)
        assert worker.once()
    assert worker.once()
    records = manager.get("observations/" + sid).json()
    first, second = [x["data"] for x in records if x["stage"] == "TURN"]
    assert first["failed_node"] == "extract" and first["result"] == "failed"
    assert first["node_ms"]["extract"] >= 0 and second["result"] == "done"
    assert first["request_id"] == second["request_id"] == op["operation_id"]
    assert "do-not-log" not in json.dumps(records)
