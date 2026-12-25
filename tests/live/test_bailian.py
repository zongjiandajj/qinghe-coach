"""No credentials and no remote requests. Exercise the transport contract and failure paths."""

import json, stat
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.adapters.context import active_run
from app.adapters import bailian as b
from app.graph.runner import start_session, run_turn
from app.domain.t01 import load_card
from app.services.scoring import score
from app.db.core import ROOT

cfg = b.Config(key="demo-test-fixture")


class Reply:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return {
            "choices": [
                {"message": {"content": json.dumps(self.data, ensure_ascii=False)}}
            ]
        }


def test_c26_projections_and_unapproved(monkeypatch):
    captured = []

    def fake(url, **kwargs):
        assert (
            url == "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
        )
        assert not kwargs["follow_redirects"] and not kwargs["trust_env"]
        body = kwargs["json"]
        captured.append(body["messages"][1]["content"])
        if len(captured) == 1:
            return Reply({"actions": [dict(kind="ask_order", quote="单号")]})
        return Reply(dict(reply="订单号是 T-7777。"))

    monkeypatch.setattr(b.httpx, "post", fake)
    run = b.Run(cfg)
    m = active_run.set(run)
    try:
        r = run_turn(start_session(load_card("L-12@1"))[0], "可以告诉我单号么")
    finally:
        active_run.reset(m)
    assert r.reply == "订单号是 T-2048。" and r.fallback
    assert "T-2048" not in captured[0] and "T-2048" in captured[1]
    assert all(
        "SYNTH_" not in text and "晚了一天" not in text and "policy" not in text
        for text in captured
    )
    assert run.usage[-1]["status"] == "UNAPPROVED_REPLY"


def test_c26_timeout_invalid_schema_bad_quote(monkeypatch):
    s = start_session(load_card("L-12@1"))[0]
    run = b.Run(cfg)

    def timeout(*a, **kw):
        raise b.httpx.ReadTimeout("demo-test-fixture")

    monkeypatch.setattr(b.httpx, "post", timeout)
    assert run.extract(s, "请您再描述一下？") == ["ambiguous"]
    assert run.buyer({"opening": "公开", "summary": {}}, "已核实") == ("已核实", True)
    assert "demo-test-fixture" not in str(run.usage)
    monkeypatch.setattr(
        b.httpx, "post", lambda *a, **kw: Reply({"reply": "已核实", "hidden": True})
    )
    assert run.buyer({"opening": "公开", "summary": {}}, "已核实")[1]
    assert run.extract(s, "请您再描述一下？") == ["ambiguous"]
    assert [r["status"] for r in run.usage] == ["NETWORK_ERROR"] * 2 + [
        "INVALID_JSON"
    ] * 4
    assert [x["attempt"] for x in run.usage if x["role"] == "buyer"] == [1, 1, 2]
    assert run.usage[3]["fallback"]
    mark = dict(turn=1, quote="顾客的虚构发言", score=20, reason="无效引文")
    monkeypatch.setattr(
        b.httpx,
        "post",
        lambda *a, **kw: Reply(dict(resolution=mark, communication=mark)),
    )
    for h in json.loads((ROOT / "examples/pilot.json").read_text())["traces"][0][
        "turns"
    ]:
        s = run_turn(s, h["text"]).state
    out = score(s, run)
    assert (
        out["serious"]
        and out["total"] is None
        and out["items"]["communication"]["score"] is None
    )
    assert out["usage"][-1]["status"] == "BAD_QUOTE"


def test_c26_cloud_preflight(monkeypatch, tmp_path):
    path = tmp_path / "secret.json"
    monkeypatch.setattr(b, "SETTINGS", path)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setattr(b.httpx, "post", lambda *a, **kw: Reply(dict(reply="OK")))
    with TestClient(app, base_url="http://127.0.0.1") as c:
        from app.main import user

        from types import SimpleNamespace

        app.dependency_overrides[user] = lambda: SimpleNamespace(scope="test")
        try:
            data = dict(key="demo-test-fixture", workspace="bad/url")
            res = c.post("/api/v1/model", json=data)
            assert res.status_code == 422 and "demo-test-fixture" not in res.text
            data["workspace"] = "ws-fixture"
            assert (
                c.post(
                    "/api/v1/model",
                    json=data,
                    headers={"Origin": "https://example.com"},
                ).status_code
                == 403
            )
            res = c.post("/api/v1/model", json=data)
            assert res.json()["enabled"] and "demo-test-fixture" not in res.text
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            assert b.config().url.startswith(
                "https://ws-fixture.cn-beijing.maas.aliyuncs.com/"
            )
            assert (
                not c.post("/api/v1/model/clear", json={}).json()["enabled"]
                and not path.exists()
            )
        finally:
            app.dependency_overrides.clear()


def test_c25_live_requires_separate_inputs(tmp_path):
    import os
    from pathlib import Path
    from scripts.live_eval import evaluate

    labels = os.getenv("COACH_BLIND_JSONL")
    if not (labels and os.getenv("COACH_EVAL_LIVE") == "1" and b.config()):
        pytest.skip(
            "C25 requires real Bailian configuration and independently labeled unseen samples"
        )
    result = evaluate(Path(labels), b.config())
    (tmp_path / "comparison.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    assert result["eligible"] == result["n"]


def test_buyer_repeat_and_tone(monkeypatch):
    seen = []

    def fake(url, **kw):
        data = json.loads(kw["json"]["messages"][1]["content"])
        if "当前" in data:
            return Reply(dict(actions=[dict(kind="ask_order", quote=data["当前"])]))
        if "待查发言" in data:
            return Reply(dict(ok=True))
        assert "合法表达" not in data and "template" not in data
        seen.append(data)
        return Reply(
            dict(
                reply="T-2048，帮我看下吧" if len(seen) == 1 else "刚才说过了呀，T-2048"
            )
        )

    monkeypatch.setattr(b.httpx, "post", fake)
    run = b.Run(cfg)
    token = active_run.set(run)
    try:
        s = start_session(load_card("L-12@1"))[0]
        for _ in range(2):
            s = run_turn(s, "请给我订单编号。").state
    finally:
        active_run.reset(token)
    assert s.history[1].reply.startswith("刚才说过了")
    assert seen[1]["前几轮"] == [
        {"客服": "请给我订单编号。", "买家": "T-2048，帮我看下吧"}
    ]
    assert seen[0]["语气"] != seen[1]["语气"] and "晚了一天" not in str(seen)


def test_nonliteral_complaint_guard(monkeypatch):
    from app.domain.catalog import additional_cards

    scenario = next(s for s in additional_cards() if s["family"] == "escalation")
    s = start_session(scenario)[0]
    run = b.Run(cfg)

    def fake(url, **kw):
        text = json.loads(kw["json"]["messages"][1]["content"])["当前"]
        return Reply({"actions": [dict(kind="offer_application", quote=text)]})

    monkeypatch.setattr(b.httpx, "post", fake)
    assert run.extract(
        s,
        "我来代您提交升级申请。主管是否受理要以工单回执为准，您可以在工单详情中查看进度。",
    ) == ["offer_application", "explain_limit"]
    assert run.usage[-1]["supplement"] == "explain_limit"
    for text in [
        "不用以工单回执为准。",
        "能以工单回执为准吗？",
        "您说以工单回执为准。",
        "以仓库回执为准。",
    ]:
        assert run.extract(s, text) == ["offer_application"]


def test_v04_guard_fails_closed_and_rewrites(monkeypatch):
    from app.domain import customer

    s = start_session(load_card("L-12@1"))[0]
    ctx = customer.visible_context(s, {}, "", "opening")
    responses = iter(
        [
            {"reply": "快递晚到了，还害我损失了工资，能赔吗？"},
            {"ok": False},
            {"reply": "快递来迟了，可以赔偿吗？"},
            {"ok": True},
        ]
    )
    monkeypatch.setattr(b.httpx, "post", lambda *a, **kw: Reply(next(responses)))
    run = b.Run(cfg)
    answer, used = run.buyer({}, "原始开场", tone="opening", context=ctx)
    assert not used and answer == "快递来迟了，可以赔偿吗？"
    assert run.usage[0]["status"] == "UNSUPPORTED_MEANING" and run.usage[2]["accepted"]
    responses = iter([{"reply": "快递到得太晚了，可以赔偿吗？"}, {"ok": "yes"}])
    assert run.buyer({}, "原始开场", tone="opening", context=ctx) == ("原始开场", True)
    assert run.usage[-2]["status"] == "CHECK_UNAVAILABLE" and run.usage[-2]["fallback"]


def test_v04_guess_is_not_disclosure_or_repeat():
    from app.domain import customer
    from app.adapters.dialogue import reject
    from dataclasses import replace

    s = start_session(load_card("L-12@1"))[0]
    ctx = customer.visible_context(s, {}, "T-2048 昨天才到，晚了一天。", "normal")
    assert all(x not in str(ctx) for x in ["T-2048", "昨天才到", "晚了一天", "SYNTH_"])
    assert customer.private_leak(s, "是 T 2048 啊", [])
    assert reject("需要赔100元。", ctx, "normal", None) == "UNAPPROVED_REPLY"
    assert reject("我帮您提交审核", ctx, "normal", None) == "ROLE"
    repeat = dict(ctx, 本轮要给={"order_ref": "T-2048"})
    assert (
        reject("刚才发了T-2048，还要等多久？", repeat, "repeat", None)
        == "EXTRA_QUESTION"
    )
    assert reject("刚才发了T-2048。", repeat, "repeat", None) is None
    ctx = customer.visible_context(
        replace(s, disclosed=["order_ref"]),
        {"summary": {"order_ref": "T-2048"}},
        "等一下",
        "impatient",
    )
    assert reject("T-2048，到底等多久？", ctx, "impatient", None) == "OLD_ID"


def test_v04_reaction_progress_and_legacy_restore():
    from app.domain import customer
    from app.domain.t02 import Plan
    from app.services.scoring import restore
    from dataclasses import asdict, replace

    s = start_session(load_card("L-12@1"))[0]
    old = asdict(s)
    for name in (
        "persona",
        "intensity",
        "opening",
        "opening_usage",
        "pressure",
        "reactions",
        "probe",
    ):
        del old[name]
    assert restore(old).intensity == "standard"
    s = customer.setup(s, "hurried")
    assert s.pressure == 2
    s, tone = customer.evolve(s, Plan("CLARIFY"), "麻烦您稍等一下")
    assert s.pressure == 4 and tone == "impatient"
    s, tone = customer.evolve(
        replace(s, candidates=["ask_time"]),
        Plan("GIVE_DELAY", ["delay"]),
        "不好意思，您哪天收到的？",
    )
    assert s.pressure == 3 and tone == "reassured"
    assert [x["before"] for x in s.reactions] == ["有些着急", "明显不满"]
