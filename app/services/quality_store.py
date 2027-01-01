"""Evaluation-only store. Frozen dialogues, no writes to learner scores or task tables."""

from datetime import datetime, timezone
from functools import lru_cache
from types import SimpleNamespace
import json, inspect
import threading
from app.db.core import engine, one, many, sql, uid, ROOT
from app.domain.business import CATEGORY_BY_SCENE
from app.services import quality as q, observability as obs
from app.services.quality_samples import specimens

VISIBLE = "(s.report_id IS NULL OR EXISTS(SELECT 1 FROM report p WHERE p.id=s.report_id AND NOT p.held))"


def insert(c, scope, source, doc, reference=None, original=None, report_id=None):
    if not q.clean(doc):
        raise ValueError("sensitive")
    frozen = q.Transcript.model_validate(doc).model_dump()
    ref = q.grade(frozen, reference) if reference else None
    sid = uid()
    if sql(
        c,
        """INSERT INTO qa_sample(id,scope,source,fingerprint,frozen,reference,labeled,original,report_id)
               VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        sid,
        scope,
        source,
        q.fingerprint(frozen),
        frozen,
        ref,
        datetime.now(timezone.utc) if ref else None,
        original,
        report_id,
    ).rowcount:
        return sid


def seed_examples(c, scope):
    for source, doc, ref in specimens():
        insert(c, scope, source, doc, ref)
    seed_benchmarks(c, scope)


def collect(c, scope, amount):
    # Take at most one case per category before taking a second. No verdict filter.
    candidates = many(
        c,
        """SELECT p.id,d.state,v.assessment FROM report p JOIN review v ON v.id=p.review
        JOIN drill d ON d.id=v.drill JOIN assignment a ON a.id=d.assignment
        WHERE a.scope=%s AND NOT p.held AND d.status='PUBLISHED' AND a.mode<>'retry'
        AND NOT EXISTS(SELECT 1 FROM qa_sample WHERE report_id=p.id) ORDER BY random()""",
        scope,
    )
    buckets = {}
    for row in candidates:
        st = row["state"]
        cat = CATEGORY_BY_SCENE[st["card"]["scene"]]
        buckets.setdefault(cat, []).append(row)
    count = 0
    skipped = 0
    while any(buckets.values()) and count < amount:
        for cat, rows in buckets.items():
            if not rows:
                continue
            row = rows.pop()
            s = row["state"]
            card = s["card"]
            try:
                doc = q.Transcript.model_validate(
                    dict(
                        category=cat,
                        title=card.get("title") or card["scene"] + "练习",
                        opening=s.get("opening") or card["public"]["opening"],
                        policy=card["public"]["policy"],
                        history=[
                            dict(
                                text=t["text"],
                                reply=t["reply"] or "",
                                operations=[
                                    op["detail"]
                                    for op in s.get("operations", [])
                                    if op["turn"] == i
                                ],
                            )
                            for i, t in enumerate(s["history"])
                        ],
                    )
                ).model_dump()
                first = q.original(doc, row["assessment"])
                if insert(
                    c, scope, "history", doc, original=first, report_id=row["id"]
                ):
                    count += 1
                else:
                    skipped += 1
            except (KeyError, ValueError, TypeError):
                skipped += 1
            if count >= amount:
                break
    return dict(added=count, skipped=skipped)


@lru_cache(maxsize=1)
def rule_version():
    return q.digest(
        [
            inspect.getsource(x)
            for x in (q.rules, q.bailian.local_extract, q.scripted.extract, q.grade)
        ]
    )


@lru_cache(maxsize=1)
def practice_version():
    from app.adapters import local_risk
    from app.domain import clauses

    return q.digest([
        rule_version(),
        inspect.getsource(q.bailian.practice_reading),
        inspect.getsource(local_risk),
        inspect.getsource(clauses),
    ])


def arm_id(arm):
    engine = arm["engine"]
    if engine == "cloud":
        source = q.PROMPTS.get(arm["prompt"], "") + q.OUTPUT
    elif engine == "practice":
        source = practice_version()
    elif engine == "original":
        source = ""
    else:
        source = rule_version()
    return q.digest([q.VERSION, arm, source])[:10]


def create_batch(c, u, cases, request, kind="manual"):
    conf = {k: getattr(request, k).model_dump() for k in ("a", "b")}
    conf["versions"] = {k: arm_id(conf[k]) for k in ("a", "b")}
    conf["version"] = q.VERSION
    conf["kind"] = kind
    bid = uid()
    fingerprint = q.digest([[s["frozen"], s["reference"]] for s in cases])
    sql(
        c,
        "INSERT INTO qa_batch(id,scope,source,author,config,digest,base) VALUES (%s,%s,%s,%s,%s,%s,%s)",
        bid,
        u.scope,
        request.source,
        u.id,
        conf,
        fingerprint,
        request.base,
    )
    for i, s in enumerate(cases):
        out = []
        for k in ("a", "b"):
            arm = conf[k]
            out.append(
                None
                if arm["engine"] == "cloud"
                else q.predict(s["frozen"], arm, s["original"])
            )
        sql(
            c,
            "INSERT INTO qa_pair(batch,sample,idx,a,b) VALUES(%s,%s,%s,%s,%s)",
            bid,
            s["id"],
            i,
            *out,
        )
    return dict(id=bid, total=len(cases), digest=fingerprint)


def once():
    # One paid call per lease. Never retry an interrupted billed request automatically.
    with engine.begin() as c:
        r = one(
            c,
            """SELECT q.*,r.config,r.scope,s.frozen,p.held FROM qa_pair q JOIN qa_batch r ON r.id=q.batch
            JOIN qa_sample s ON s.id=q.sample AND s.scope=r.scope LEFT JOIN report p ON p.id=s.report_id
            WHERE NOT r.stopped AND (q.a IS NULL OR q.b IS NULL) AND (q.lease IS NULL OR q.lease<now())
            ORDER BY r.created,q.idx FOR UPDATE OF q SKIP LOCKED LIMIT 1""",
        )
        if not r:
            return False
        side = "a" if r.a is None else "b"
        token = uid()
        arm = r.config[side]
        sql(
            c,
            "UPDATE qa_pair SET token=%s,lease=now()+interval '90 seconds' WHERE batch=%s AND sample=%s",
            token,
            r.batch,
            r.sample,
        )
    try:
        if r.held:
            out = {"error": "WITHDRAWN"}
        elif r.token:
            out = {"error": "INTERRUPTED"}
        elif not q.clean(r.frozen):
            # A rejected input is not a billable model attempt.
            out = {"error": "SENSITIVE_INPUT"}
        elif arm_id(arm) != r.config["versions"][side]:
            out = {"error": "VERSION_CHANGED"}
        else:
            with (
                obs.observe(r.scope, r.batch, "EVAL_" + side.upper(), r.idx),
                obs.measure("eval", arm["model"]) as m,
            ):
                out = q.predict(r.frozen, arm)
                if out.get("error"):
                    m["status"] = out["error"]
    except Exception as exc:
        print("Quality evaluation", type(exc).__name__, flush=True)
        out = {"error": "EVAL_ERROR"}
    with engine.begin() as c:
        sql(
            c,
            f"""UPDATE qa_pair q SET {side}=%s,lease=NULL,token=NULL FROM qa_batch b
                    WHERE q.batch=b.id AND NOT b.stopped AND q.batch=%s AND q.sample=%s AND q.token=%s""",
            out,
            r.batch,
            r.sample,
            token,
        )
    return True


def loop():
    import time

    while True:
        try:
            if not once():
                time.sleep(0.65)
        except Exception as exc:
            print("Quality worker", type(exc).__name__, flush=True)
            time.sleep(3)


def background():
    threading.Thread(target=loop, daemon=True, name="quality-evaluation").start()


def pools(c, u):
    counts = {
        x["source"]: x
        for x in many(
            c,
            f"""SELECT source,count(*) AS total,count(reference) AS labeled FROM qa_sample s WHERE s.scope=%s AND {VISIBLE} GROUP BY source""",
            u.scope,
        )
    }
    return [
        dict(
            id=k,
            title=v,
            total=counts.get(k, {}).get("total", 0),
            labeled=counts.get(k, {}).get("labeled", 0),
        )
        for k, v in q.POOLS.items()
    ]


def history(c, scope, source):
    return many(
        c,
        """SELECT r.id,r.config,r.created,r.base,r.stopped,r.digest,count(*) n,
            count(*) FILTER(WHERE q.a IS NOT NULL AND q.b IS NOT NULL) done,
            count(*) FILTER(WHERE q.a ? 'error' OR q.b ? 'error') errors
            FROM qa_batch r JOIN qa_pair q ON q.batch=r.id WHERE r.scope=%s AND r.source=%s
            GROUP BY r.id ORDER BY r.created DESC""",
        scope,
        source,
    )


def select(c, scope, source, batch=None):
    if batch:
        return many(
            c,
            f"""SELECT s.*,p.a,p.b FROM qa_sample s JOIN qa_pair p ON s.id=p.sample JOIN qa_batch r ON r.id=p.batch
            WHERE r.id=%s AND r.scope=%s AND s.scope=r.scope AND s.source=%s AND {VISIBLE} ORDER BY p.idx""",
            batch,
            scope,
            source,
        )
    return many(
        c,
        f"""SELECT s.* FROM qa_sample s WHERE s.scope=%s AND s.source=%s AND {VISIBLE} ORDER BY s.created,s.id""",
        scope,
        source,
    )


def public_case(s):
    # Explicit allow-list. No ids of underlying reports, stored assessments or labels for open tasks.
    return dict(
        id=s["id"],
        title=s["frozen"]["title"],
        category=s["frozen"]["category"],
        turns=len(s["frozen"]["history"]),
    )


def page(c, u, source, batch, category):
    runs = history(c, u.scope, source)
    selected = next((r for r in runs if r["id"] == batch), None)
    if batch and not selected:
        return None
    rows = []
    waiting = []
    all_samples = select(c, u.scope, source)
    for s in all_samples:
        if not s["reference"]:
            waiting.append(public_case(s))
    previous = {}
    if selected and selected["base"]:
        previous = {
            r["id"]: r["b"] for r in select(c, u.scope, source, selected["base"])
        }
    defaults = dict(
        a=q.Arm(engine="keyword").model_dump(), b=q.Arm(engine="local").model_dump()
    )
    if source == "history":
        defaults["a"] = q.Arm(engine="local").model_dump()
        defaults["b"] = q.Arm(engine="original").model_dump()
    for s in select(c, u.scope, source, batch) if batch else all_samples:
        if not s["reference"]:
            continue
        r = dict(public_case(s), reference=s["reference"])
        for key in ("a", "b"):
            out = (
                s[key]
                if batch
                else q.predict(s["frozen"], defaults[key], s["original"])
            )
            r[key] = out
            r[key + "_issues"] = q.issues(r["reference"], out) if out else []
        r["movement"] = q.movement(r)
        r["anchor_match"] = q.anchor_match(r)
        if s["id"] in previous and previous[s["id"]]:
            r["previous"] = q.issues(r["reference"], previous[s["id"]])
        rows.append(r)
    filtered = [r for r in rows if not category or r["category"] == category]
    by_scene = {k: q.summarize([r for r in rows if r["category"] == k]) for k in q.CATS}
    return dict(
        pools=pools(c, u),
        waiting=waiting,
        rows=filtered,
        summary=q.summarize(filtered),
        by_scene=by_scene,
        runs=runs,
        active=selected,
        config=selected["config"] if selected else defaults,
        source=source,
        category=category,
        models=q.MODEL_IDS,
        prompts=q.PROMPTS,
        version=q.VERSION,
    )


def seed_benchmarks(c, scope):
    """Only local predictions on startup. A packaged live run can be viewed without billing."""
    cases = select(c, scope, "demo")
    if not cases:
        return
    prior = one(
        c,
        """SELECT * FROM qa_batch WHERE scope=%s AND source='demo' AND config->>'kind'='automatic'
                ORDER BY created DESC LIMIT 1""",
        scope,
    )
    a, b = q.Arm(engine="local"), q.Arm(engine="boundary")
    fingerprint = q.digest([[s["frozen"], s["reference"]] for s in cases])
    if (
        not prior
        or prior.digest != fingerprint
        or prior.config["versions"]["b"] != arm_id(b.model_dump())
    ):
        base = prior.id if prior and prior.digest == fingerprint else None
        create_batch(
            c,
            SimpleNamespace(scope=scope, id=None),
            cases,
            SimpleNamespace(a=a, b=b, source="demo", base=base),
            "automatic",
        )
    # Keep captured model outputs distinct from local reruns and independently labeled examples.
    artifact = ROOT / "docs/v11/cloud-run.json"
    if not artifact.is_file() or one(
        c, "SELECT id FROM qa_batch WHERE scope=%s AND config->>'kind'='example'", scope
    ):
        return
    record = json.loads(artifact.read_text())
    index = {s["fingerprint"]: s for s in cases}
    sample_ids = []
    inputs = []
    for row in record["items"]:
        doc = row["dialogue"]
        s = index.get(q.fingerprint(doc))
        if (
            not s
            or dict(s["frozen"], reference=s["reference"], original=s["original"])
            != doc
        ):
            return
        if not row.get("a") or not row.get("b"):
            return
        inputs.append([s["frozen"], s["reference"]])
        sample_ids.append(s["id"])
    if q.digest(inputs) != record["digest"]:
        return
    bid = uid()
    sql(
        c,
        "INSERT INTO qa_batch(id,scope,source,config,digest) VALUES(%s,%s,'demo',%s,%s)",
        bid,
        scope,
        dict(record["config"], kind="example"),
        record["digest"],
    )
    for i, row in enumerate(record["items"]):
        sql(
            c,
            "INSERT INTO qa_pair(batch,sample,idx,a,b) VALUES(%s,%s,%s,%s,%s)",
            bid,
            sample_ids[i],
            i,
            row["a"],
            row["b"],
        )
