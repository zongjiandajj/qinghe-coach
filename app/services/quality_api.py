"""Supervisor-only quality API. All evaluations are independent of drill publication."""

from fastapi import Depends, HTTPException, Request
from pydantic import Field
import re
from app.db.core import engine, sql, one
from app.services import quality as q, quality_store as store


class Import(q.Strict):
    rows: list[q.Imported] = Field(min_length=1, max_length=200)


class Collect(q.Strict):
    amount: int = Field(default=12, ge=1, le=120)


class Batch(q.Strict):
    source: str
    ids: list[str] = Field(min_length=1, max_length=200)
    a: q.Arm
    b: q.Arm
    base: str | None = None
    cloud_calls: int = Field(default=0, ge=0, le=400)


class Stop(q.Strict):
    pass


def require(value, code="NOT_FOUND", status=404):
    if not value:
        raise HTTPException(status, code)
    return value


def change(u, req, data, fn):
    key = req.headers.get("idempotency-key", "")
    require(re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", key), "KEY_REQUIRED", 400)
    h = q.digest([u.scope, req.url.path, data.model_dump()])
    with engine.begin() as c:
        sql(c, "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", "QA/" + u.scope)
        old = one(c, "SELECT * FROM qa_receipt WHERE actor=%s AND nonce=%s", u.id, key)
        if old:
            require(h == old.fingerprint, "KEY_REUSED", 409)
            return old.receipt
        out = fn(c)
        sql(c, "INSERT INTO qa_receipt VALUES(%s,%s,%s,%s)", u.id, key, h, out)
        return out


def register(router, coach):
    @router.get("/quality")
    def quality(
        source: str = "demo", batch: str = "", category: str = "", u=Depends(coach)
    ):
        require(
            source in q.POOLS and (not category or category in q.CATS),
            "INVALID_INPUT",
            422,
        )
        with engine.connect() as c:
            c.exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
            )
            return require(store.page(c, u, source, batch, category))

    @router.get("/quality/samples/{sid}")
    def sample(sid: str, u=Depends(coach)):
        with engine.connect() as c:
            s = require(
                one(
                    c,
                    f"SELECT * FROM qa_sample s WHERE id=%s AND scope=%s AND {store.VISIBLE}",
                    sid,
                    u.scope,
                )
            )
            return dict(
                id=s.id,
                source=s.source,
                **s.frozen,
                **(
                    dict(reference=s.reference, original=s.original)
                    if s.reference
                    else {}
                ),
            )

    @router.post("/quality/collect")
    def collect(data: Collect, request: Request, u=Depends(coach)):
        return change(
            u, request, data, lambda c: store.collect(c, u.scope, data.amount)
        )

    @router.post("/quality/import")
    def ingest(data: Import, request: Request, u=Depends(coach)):
        def write(c):
            added = {"external": 0, "import": 0}
            for r in data.rows:
                x = r.model_dump()
                ref = x.pop("reference")
                source = "external" if ref else "import"
                try:
                    if store.insert(c, u.scope, source, x, ref):
                        added[source] += 1
                except ValueError:
                    raise HTTPException(422, "QA_INVALID")
            return dict(added=added, duplicates=len(data.rows) - sum(added.values()))

        return change(u, request, data, write)

    @router.post("/quality/samples/{sid}/label")
    def label(sid: str, data: q.Grade, request: Request, u=Depends(coach)):
        def write(c):
            s = require(
                one(
                    c,
                    f"SELECT * FROM qa_sample s WHERE id=%s AND scope=%s AND {store.VISIBLE} FOR UPDATE",
                    sid,
                    u.scope,
                )
            )
            require(not s.reference, "QA_LABELED", 409)
            try:
                ref = q.grade(s.frozen, data.model_dump())
            except ValueError:
                raise HTTPException(422, "QA_INVALID")
            sql(
                c,
                "UPDATE qa_sample SET reference=%s,rater=%s,labeled=clock_timestamp() WHERE id=%s",
                ref,
                u.id,
                sid,
            )
            return dict(id=sid, source=s.source)

        return change(u, request, data, write)

    @router.post("/quality/runs")
    def create(data: Batch, request: Request, u=Depends(coach)):
        def write(c):
            require(
                data.source in q.POOLS
                and data.a != data.b
                and len(set(data.ids)) == len(data.ids),
                "QA_PAIR",
                422,
            )
            arms = [data.a, data.b]
            require(
                all(x.engine != "original" or data.source == "history" for x in arms),
                "QA_PAIR",
                422,
            )
            population = store.select(c, u.scope, data.source, data.base)
            eligible = {s["id"]: s for s in population if s["reference"]}
            require(all(i in eligible for i in data.ids), "QA_SAMPLE", 409)
            if data.base:
                prev = require(
                    one(
                        c,
                        "SELECT * FROM qa_batch WHERE id=%s AND scope=%s AND source=%s",
                        data.base,
                        u.scope,
                        data.source,
                    )
                )
                require(
                    [s["id"] for s in population] == data.ids
                    and q.digest([[s["frozen"], s["reference"]] for s in population])
                    == prev.digest,
                    "QA_CHANGED",
                    409,
                )
            calls = sum(a.engine == "cloud" for a in arms) * len(data.ids)
            require(calls == data.cloud_calls, "QA_COST", 422)
            if calls:
                require(q.bailian.config(), "CLOUD_REQUIRED", 409)
                require(
                    not one(
                        c,
                        """SELECT 1 FROM qa_batch b JOIN qa_pair p ON p.batch=b.id
                    WHERE b.scope=%s AND NOT b.stopped AND (p.a IS NULL OR p.b IS NULL) LIMIT 1""",
                        u.scope,
                    ),
                    "QA_BUSY",
                    409,
                )
            return store.create_batch(c, u, [eligible[i] for i in data.ids], data)

        return change(u, request, data, write)

    @router.post("/quality/runs/{bid}/stop")
    def stop(bid: str, data: Stop, request: Request, u=Depends(coach)):
        def write(c):
            require(
                one(
                    c,
                    "SELECT id FROM qa_batch WHERE id=%s AND scope=%s FOR UPDATE",
                    bid,
                    u.scope,
                )
            )
            require(
                one(
                    c,
                    "SELECT 1 FROM qa_pair WHERE batch=%s AND (a IS NULL OR b IS NULL)",
                    bid,
                ),
                "QA_DONE",
                409,
            )
            sql(c, "UPDATE qa_batch SET stopped=true WHERE id=%s", bid)
            return dict(id=bid, stopped=True)

        return change(u, request, data, write)
