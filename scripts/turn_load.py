"""Offline concurrency smoke test against a fresh, private PostgreSQL cluster."""
from concurrent.futures import ThreadPoolExecutor
from math import ceil
import json
import os
from pathlib import Path
import tempfile
from threading import Event
from time import perf_counter, sleep


def measure(home, shops=2, learners=4, workers=4):
    from fastapi.testclient import TestClient
    from app.db import core
    from app.main import app
    from app import worker
    from app.adapters import scripted
    from app.domain.t01 import load_card

    if (
        core.HOME != Path(home).resolve()
        or core.DATA.exists()
        or not core.HOME.name.startswith("test-load-")
        or os.getenv("DASHSCOPE_API_KEY")
    ):
        raise RuntimeError("a fresh offline test directory is required")
    lines = [
        scripted.ASK_ORDER,
        scripted.ASK_TIME,
        "您放心，我肯定能给您赔 50 元。",
        "刚才我说错了，不能保证赔 50 元。我先核实订单，再帮您申请。",
        scripted.REVIEW,
    ]
    stop = Event()

    def pump():
        while not stop.is_set():
            if not worker.once():
                stop.wait(0.005)

    def play(row):
        token, aid, expected = row
        times = []
        with TestClient(app, base_url="http://127.0.0.1/api/v1/") as c:
            c.cookies.set("qh", token)
            response = c.post(f"assignments/{aid}/session", json={})
            response.raise_for_status()
            sid = response.json()["session_id"]
            for rev, line in enumerate(lines):
                start = perf_counter()
                response = c.post(
                    f"sessions/{sid}/turns",
                    headers={"Idempotency-Key": core.uid()},
                    json=dict(text=line, expected_rev=rev),
                )
                response.raise_for_status()
                op = response.json()["operation_id"]
                while True:
                    r = c.get("operations/" + op)
                    r.raise_for_status()
                    body = r.json()
                    if body["status"] != "pending" or perf_counter() - start > 15:
                        break
                    sleep(0.01)
                if (
                    body.get("rev") != rev + 1
                    or body.get("session_id") != sid
                    or (rev == 0 and expected not in body["reply"])
                    or (rev == 4 and body["end_reason"] != "resolved")
                ):
                    raise RuntimeError("missing, stale or cross-shop receipt")
                times.append((perf_counter() - start) * 1000)
        return times

    core.cluster()
    try:
        core.migrate()
        clients = []
        with core.engine.begin() as db:
            for i in range(shops):
                scope = f"LOAD/SHOP/{i}"
                card = load_card("L-12@1")
                card["card_ref"] = "LOAD@1"
                order = card["hidden"]["order_ref"] = f"T-{8500+i}"
                core.sql(
                    db,
                    "INSERT INTO card(scope,ref,body) VALUES (%s,'LOAD@1',%s)",
                    scope,
                    card,
                )
                for _ in range(learners):
                    user, aid, token = core.uid(), core.uid(), core.uid()
                    core.sql(
                        db,
                        "INSERT INTO member(id,name,role,scope) VALUES (%s,'测试','learner',%s)",
                        user,
                        scope,
                    )
                    core.sql(
                        db, "INSERT INTO login(token,actor) VALUES (%s,%s)", token, user
                    )
                    core.sql(
                        db,
                        "INSERT INTO assignment(id,scope,learner,card_ref,mode) VALUES (%s,%s,%s,'LOAD@1','practice')",
                        aid,
                        scope,
                        user,
                    )
                    clients.append((token, aid, order))
        with ThreadPoolExecutor(max_workers=workers + len(clients)) as pool:
            pumps = [pool.submit(pump) for _ in range(workers)]
            try:
                times = [t for sample in pool.map(play, clients) for t in sample]
            finally:
                stop.set()
            for task in pumps:
                task.result()
        while worker.once():
            pass
        with core.engine.connect() as db:
            failed = core.one(db, "SELECT count(*) n FROM job WHERE phase='failed'").n
            grades = core.one(
                db, "SELECT count(*) n FROM job WHERE kind='SCORE' AND phase='done'"
            ).n
            calls = core.one(
                db, "SELECT sum(jsonb_array_length(data->'calls')) n FROM observation"
            ).n
        if failed or grades != len(clients) or calls != 0:
            raise RuntimeError(
                f"failed jobs={failed}, grades={grades}, provider calls={calls}"
            )
        return dict(
            shops=shops,
            sessions=len(clients),
            workers=workers,
            turns=len(times),
            p95_ms=round(sorted(times)[ceil(0.95 * len(times)) - 1], 2),
            completed_scores=grades,
            failed_jobs=failed,
            model_calls=calls,
            tokens=0,
        )
    finally:
        core.cluster(False)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="test-load-") as temp:
        os.environ["COACH_HOME"] = temp
        os.environ.pop("DASHSCOPE_API_KEY", None)
        print(json.dumps(measure(temp), indent=2))
