"""Bounded, supervisor-only diagnostics. Telemetry failures never retry a business job."""

from contextlib import contextmanager
from contextvars import ContextVar
from math import ceil
import re
import time

from fastapi import Body, Depends, Query, HTTPException
from app.db.core import engine, sql, many, uid

_current = ContextVar("current_stage", default=None)
_call = ContextVar("provider_call", default=None)
CODES = set(
    """ok NETWORK_ERROR TIMEOUT INVALID_JSON KEY_INVALID NO_PERMISSION RATE_LIMIT MODEL_UNAVAILABLE BAD_QUOTE
PARTIAL_ADVICE ROLE UNAPPROVED_REPLY OLD_ID MISSING_FACT REPEATED EXTRA_QUESTION CHECK_UNAVAILABLE
UNSUPPORTED_MEANING INVALID_MARK CLOUD_REQUIRED EVAL_ERROR ERROR""".split()
)
NODES = set("validate extract record route prepare respond commit".split())


def provider_usage(body):
    record = _call.get()
    if record is None or not isinstance(body, dict):
        return
    usage = body.get("usage")
    if not isinstance(usage, dict):
        return
    for field, key in [("prompt_tokens", "input"), ("completion_tokens", "output")]:
        v = usage.get(field)
        if type(v) is int and 0 <= v <= 10**9:
            record[key] = v


def timed_out():
    if _call.get() is not None:
        _call.get()["timeout"] = True


@contextmanager
def measure(role, model, item=None):
    """Keep the same usage object until post-response validation has finished."""
    item = item if item is not None else dict(status="ok")
    item.update(role=role, model=model)
    start = time.monotonic()
    record = _current.get()
    if record is not None:
        record["calls"].append(item)
        item["offset"] = round((start - record["start"]) * 1000)
    token = _call.set(item)
    try:
        yield item
    except Exception as exc:
        item["status"] = (
            str(exc)
            if str(exc) in CODES or re.fullmatch("HTTP_[0-9]{3}", str(exc))
            else "ERROR"
        )
        raise
    finally:
        item["ms"] = round((time.monotonic() - start) * 1000)
        _call.reset(token)


def public_call(item):
    code = "TIMEOUT" if item.get("timeout") else item["status"]
    if code not in CODES and not re.fullmatch("HTTP_[0-9]{3}", code):
        code = "ERROR"
    return dict(
        role=item["role"],
        model=item["model"],
        status=code,
        ms=item["ms"],
        offset=item["offset"],
        input=item.get("input"),
        output=item.get("output"),
        fallback=bool(item.get("fallback")),
        override=bool(item.get("override")),
    )


def store(scope, trace, stage, source, data):
    with engine.begin() as c:
        c.exec_driver_sql("SET LOCAL lock_timeout='250ms'")
        sql(
            c,
            "INSERT INTO observation(id,scope,trace,stage,source,data) VALUES(%s,%s,%s,%s,%s,%s)",
            uid(),
            scope,
            trace,
            stage,
            source,
            data,
        )


@contextmanager
def observe(scope, trace, stage, seq=None, attempt=1, simulated=False):
    record = dict(start=time.monotonic(), calls=[], nodes=[], result="done")
    token = _current.set(record)
    try:
        yield record
    except Exception:
        record["result"] = "failed"
        raise
    finally:
        _current.reset(token)
        try:
            calls = [public_call(x) for x in record["calls"]]
            data = dict(
                ms=round((time.monotonic() - record["start"]) * 1000),
                seq=seq,
                attempt=attempt,
                result=record["result"],
                nodes=[n for n in record["nodes"] if n in NODES],
                calls=calls,
            )
            if "request_id" in record:
                data["request_id"] = record["request_id"]
            if "failed_node" in record:
                data["failed_node"] = record["failed_node"]
            if "node_ms" in record:
                data["node_ms"] = record["node_ms"]
            source = "simulation" if simulated else "cloud" if calls else "local"
            store(scope, trace, stage, source, data)
        except Exception as e:
            print("Observation unavailable", type(e).__name__, flush=True)


def graph_path(nodes, timings=None, failed=None):
    record = _current.get()
    if record is not None:
        record["nodes"] = nodes
        if failed in NODES:
            record["failed_node"] = failed
        if timings:
            record["node_ms"] = {k: v for k, v in timings.items() if k in NODES}


def aggregate(rows, model=None, prices=None):
    calls = [
        x for r in rows for x in r["data"]["calls"] if not model or model == x["model"]
    ]
    samples = sorted(x["ms"] for x in calls)
    known = [x for x in calls if x["input"] is not None and x["output"] is not None]
    sent = sum(x["input"] for x in known)
    received = sum(x["output"] for x in known)
    cost = None
    if known and model and prices is not None:
        cost = round((sent * prices[0] + received * prices[1]) / 1_000_000, 8)
    return dict(
        count=len(calls),
        failed=sum(x["status"] != "ok" for x in calls),
        fallback=sum(x["fallback"] for x in calls),
        known=len(known),
        input=sent,
        output=received,
        cost=cost,
        p95=samples[ceil(0.95 * len(samples)) - 1] if samples else None,
    )


def queue_snapshot(c, scope):
    """One grouped read. A timeout stays running in storage until the worker claims it."""
    from app.worker import MAX_ATTEMPTS

    groups = many(
        c,
        """WITH current_jobs AS (
           SELECT j.kind, j.created, j.expires, j.attempt,
             CASE WHEN j.phase='running' AND j.expires<=now() THEN 'expired'
                  WHEN j.phase='running' AND j.expires IS NULL THEN 'unleased'
                  WHEN j.phase='running' THEN 'active' ELSE j.phase END AS state
             FROM job j JOIN drill d ON d.id=j.drill
             JOIN assignment a ON a.id=d.assignment
             WHERE a.scope=%s AND j.phase IN ('running','ready','failed')
           )
           SELECT kind, state, count(*) n,
             count(*) FILTER (WHERE state IN ('ready','expired') AND attempt>=%s) exhausted,
             greatest(0, floor(extract(epoch FROM now()-min(created))))::bigint age,
             greatest(0, floor(extract(epoch FROM now()-min(expires))))::bigint overdue
           FROM current_jobs GROUP BY kind,state""",
        scope,
        MAX_ATTEMPTS,
    )
    buckets = {
        kind: dict(
            ready=0,
            active=0,
            expired=0,
            failed=0,
            exhausted=0,
            unleased=0,
            oldest_ready_s=None,
            overdue_s=None,
        )
        for kind in ("TURN", "SCORE")
    }
    totals = {}
    for row in groups:
        state = row["state"]
        phase = "running" if state in ("expired", "active", "unleased") else state
        totals[phase] = totals.get(phase, 0) + row["n"]
        bucket = buckets[row["kind"]]
        bucket[state] = row["n"]
        bucket["exhausted"] += row["exhausted"]
        if state == "ready":
            bucket["oldest_ready_s"] = row["age"]
        if state == "expired":
            bucket["overdue_s"] = row["overdue"]
    return totals, buckets


def register(router, coach):
    @router.get("/risk-regression")
    def regression(u=Depends(coach)):
        from app.services.regression import evaluate

        return evaluate()

    @router.post("/risk-preview")
    def preview(
        text: str = Body(embed=True, min_length=1, max_length=600, strict=True),
        u=Depends(coach),
    ):
        from app.adapters.bailian import practice_reading

        if not text.strip():
            raise HTTPException(422, "请输入虚构客服回复")
        return practice_reading(text)

    @router.get("/observations")
    def overview(
        hours: int = Query(24, ge=1, le=168),
        simulation: bool = False,
        model: str = Query("", max_length=80),
        input_rate: float | None = Query(None, ge=0, le=100000),
        output_rate: float | None = Query(None, ge=0, le=100000),
        u=Depends(coach),
    ):
        if (input_rate is None) != (output_rate is None) or (
            input_rate is not None and not model
        ):
            raise HTTPException(422, "RATE_PAIR")
        with engine.connect() as c:
            rows = many(
                c,
                """SELECT trace,stage,source,created,data FROM observation
             WHERE scope=%s AND (source='simulation')=%s AND created>=now()-%s*interval '1 hour'
             ORDER BY created DESC LIMIT 501""",
                u.scope,
                simulation,
                hours,
            )
            queue, backlog = ({}, None) if simulation else queue_snapshot(c, u.scope)
        cut = len(rows) > 500
        rows = rows[:500]
        models = sorted({x["model"] for r in rows for x in r["data"]["calls"]})
        if model:
            # The list, error histogram and totals should cover the same calls.
            # The trace endpoint still supplies the full chain.
            selected = []
            for row in rows:
                data = row["data"]
                calls = [x for x in data["calls"] if x["model"] == model]
                if calls:
                    selected.append(dict(row, data=dict(data, calls=calls)))
            rows = selected
        return dict(
            rows=rows,
            summary=aggregate(
                rows,
                model,
                (input_rate, output_rate) if input_rate is not None else None,
            ),
            models=models,
            limited=cut,
            queue=queue,
            backlog=backlog,
        )

    @router.get("/observations/{trace}")
    def detail(trace: str, u=Depends(coach)):
        with engine.connect() as c:
            rows = many(
                c,
                """SELECT trace,stage,source,created,data FROM observation
                WHERE scope=%s AND trace=%s ORDER BY created""",
                u.scope,
                trace,
            )
        if not rows:
            raise HTTPException(404, "NOT_FOUND")
        return rows
