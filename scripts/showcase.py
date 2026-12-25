"""Run a temporary, offline training class via the same HTTP and worker paths as the UI."""

import os
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


def populate():
    from fastapi.testclient import TestClient
    from app.main import app
    from app import worker
    from app.db import core
    from app.adapters import bailian
    from app.domain import mentor, casebook
    from app.services.scoring import restore

    if not core.HOME.name.startswith("test-") or core.DATA.exists() or bailian.config():
        raise RuntimeError("A fresh, private demo directory is required")
    core.cluster()
    core.migrate()
    core.seed()

    def post(c, path, data=None):
        r = c.post(path, json=data or {}, headers={"Idempotency-Key": core.uid()})
        r.raise_for_status()
        return r.json()

    def login(who):
        c = TestClient(app, base_url="http://127.0.0.1/api/v1/")
        post(c, "login", {"actor": who})
        return c

    q = login("U-02")
    group = post(
        q,
        "cohorts",
        dict(
            name="春季客服新人班",
            learners=["U-01", "U-03"],
            newcomers=["许言", "叶青"],
            practice=["R-31@1", "C-41@1"],
            exam="P-11@1",
        ),
    )

    def play(c, aid, index, exam=False):
        sid = post(c, f"assignments/{aid}/session")["session_id"]
        for _ in range(12):
            with core.engine.connect() as conn:
                row = core.one(conn, "select status,state from drill where id=%s", sid)
            if row.status != "ACTIVE":
                break
            # Synthetic trainee, used only to pre-play closed examples in a temporary database.
            s = restore(row.state)
            text = (
                "给您添麻烦了，能理解您的心情。" if not s.rev else ""
            ) + mentor.advise(s).sample
            post(c, f"sessions/{sid}/turns", dict(expected_rev=s.rev, text=text))
            if not worker.once():
                raise RuntimeError("Missing turn job")
        if row.status != "SCORING" or not worker.once():
            raise RuntimeError("Incomplete demo conversation")
        ticket = next(r for r in q.get("reviews").json() if r["session_id"] == sid)
        if exam and index == 2:
            return
        changes = {}
        reason = "模拟签认，已按演示流程核对原话。"
        if exam and index == 1:
            changes = dict(
                communication=dict(turn=1, score=10), resolution=dict(turn=3, score=0)
            )
            reason = "模拟改分，用于展示未通过时的补考和历史成绩。"
        elif not exam and index:
            changes = dict(communication=dict(turn=1, score=15))
        post(
            q,
            "reviews/" + ticket["review_id"] + "/publish",
            dict(expected_review_rev=0, edits=changes, serious=False, reason=reason),
        )

    with patch.object(
        casebook, "choose", lambda ref, history: 3 if ref == "C-41@1" else 0
    ):
        for i, who in enumerate(group["learners"]):
            c = login(who)
            tasks = c.get("cohorts").json()[0]["learners"][0]["slots"]
            play(c, tasks[0]["aid"], i)
            if i == 3:
                break
            play(c, tasks[1]["aid"], i)
            attempt = post(
                c,
                "cohorts/" + group["group_id"] + "/attempt",
                dict(learner=who, slot=3, previous=""),
            )
            play(c, attempt["assignment_id"], i, True)
    b = q.get("cohorts").json()[0]
    if (b["graduated"], b["done"], b["first_pass"], b["first_count"]) != (1, 7, 1, 2):
        raise RuntimeError("Unexpected class results")
    from scripts.incident_demo import seed

    seed()
    mock = q.get("observations?simulation=true").json()["summary"]
    if (mock["count"], mock["failed"], mock["fallback"], mock["known"]) != (7, 3, 2, 5):
        raise RuntimeError("Unexpected simulation results")
    print("体验班已生成 · 4 名虚构学员，10 场模拟对话，含模拟签认与改分", flush=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="test-showcase-") as tmp:
        os.environ["COACH_HOME"] = tmp
        os.environ["COACH_SHOWCASE"] = "1"
        os.environ.setdefault("COACH_PORT", "8780")
        os.environ.pop("DASHSCOPE_API_KEY", None)
        from app.db import core

        try:
            populate()
            if "--check" not in sys.argv:
                from scripts.serve import main

                sys.argv.append("--showcase")
                main()
        finally:
            core.cluster(False)
