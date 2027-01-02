"""Durable queue. One small claim transaction, graph outside the lock, then conditional commit."""

import time
from dataclasses import asdict
from app.db.core import engine, sql, one, uid
from app.adapters.bailian import Run, config
from app.adapters.context import active_run
from app.graph.runner import run_turn
from app.domain.turn_checks import Binding, policy_key
from app.services.scoring import restore, score
from app.services import floor, grading, tutor, observability as obs


MAX_ATTEMPTS = 3


def fail_job(c, job, drill):
    """The caller holds both rows. A scoring failure cannot undo a sent turn."""
    sql(
        c,
        "UPDATE job SET phase='failed', token=NULL, expires=NULL WHERE id=%s",
        job.id,
    )
    if job.kind == "TURN":
        if drill.status != "ACTIVE" or drill.pending != job.op:
            return
        sql(
            c,
            "UPDATE operation SET status='held' WHERE id=%s AND status='pending'",
            job.op,
        )
    elif drill.status != "SCORING":
        return
    sql(
        c,
        "UPDATE drill SET status='HELD',reason='worker_failure',pending=NULL WHERE id=%s",
        drill.id,
    )
    floor.advance(c, drill.assignment, True)


def claim():
    # Crash recovery and explicit failures share a budget. Close spent leases
    # one transaction at a time before moving on to the next available job.
    while True:
        with engine.begin() as c:
            j = one(
                c,
                """SELECT j.*,a.scope,d.rev FROM job j
                JOIN drill d ON j.drill=d.id JOIN assignment a ON a.id=d.assignment
                WHERE j.phase='ready' OR (j.phase='running' AND j.expires<=now())
                ORDER BY (j.kind='TURN') DESC,j.created,j.id
                LIMIT 1 FOR UPDATE OF d,j SKIP LOCKED""",
            )
            if not j:
                return
            if j.attempt >= MAX_ATTEMPTS:
                drill = one(c, "SELECT * FROM drill WHERE id=%s", j.drill)
                fail_job(c, j, drill)
                continue
            token = uid()
            sql(
                c,
                """UPDATE job SET phase='running',token=%s,
                expires=clock_timestamp()+interval '105 seconds',attempt=attempt+1 WHERE id=%s""",
                token,
                j.id,
            )
            return dict(j, token=token)


def compute(j):
    with engine.connect() as c:
        d = one(
            c,
            """SELECT d.state,d.assignment,a.scope,a.card_ref,o.body
               FROM drill d JOIN assignment a ON a.id=d.assignment
               JOIN operation o ON o.actor=a.learner AND o.resource=d.id
               JOIN member m ON m.id=a.learner AND m.scope=a.scope AND m.active
               JOIN card b ON b.ref=a.card_ref AND b.scope=a.scope
               WHERE d.id=%s AND a.scope=%s AND o.id=%s""",
            j["drill"],
            j["scope"],
            j["op"],
        )
        if not d:
            raise ValueError("unavailable practice scope")
        state = restore(d.state)
        body = d.body
    if not state.bound_scope and not state.bound_policy:
        # Historical snapshots predate pinning. Only upgrade after verifying ownership.
        state.bound_scope = d.scope
        state.bound_policy = policy_key(state.card)
    binding = Binding(
        d.scope,
        j["drill"],
        d.card_ref,
        state.card["scene"],
        state.card.get("policy_ref", ""),
    )
    if not binding.matches(state):
        raise ValueError("mismatched assignment snapshot")
    run = Run(config(), binding=binding)
    if j["kind"] == "SCORE":
        out = score(state, run)
        if run.cfg and out["policy_clauses"] and d.assignment != "A-01":
            # Optional commentary has no authority over grades. No DB lock during inference.
            out["_notes"] = tutor.generate(state, run)
        return out
    marker = active_run.set(run)
    try:
        r = run_turn(state, body["text"])
    finally:
        active_run.reset(marker)
    obs.graph_path(r.nodes, r.rationale["node_ms"])
    return r, run.usage


def finalize(j, output):
    with engine.begin() as c:
        policy = one(
            c,
            """SELECT b.phase FROM card b JOIN assignment a ON a.scope=b.scope AND a.card_ref=b.ref
              JOIN drill d ON d.assignment=a.id WHERE d.id=%s FOR SHARE OF b""",
            j["drill"],
        )
        if j["kind"] == "SCORE":
            a = one(
                c,
                "SELECT a.* FROM assignment a JOIN drill d ON d.assignment=a.id WHERE d.id=%s",
                j["drill"],
            )
            if a.growth_stage:
                one(c, "SELECT id FROM member WHERE id=%s FOR UPDATE", a.learner)
        d = one(c, "SELECT * FROM drill WHERE id=%s FOR UPDATE", j["drill"])
        op = one(c, "SELECT * FROM operation WHERE id=%s FOR UPDATE", j["op"])
        current = one(
            c,
            "SELECT * FROM job WHERE id=%s AND token=%s AND phase='running' AND expires>clock_timestamp() FOR UPDATE",
            j["id"],
            j["token"],
        )
        if not current or policy.phase == "withdrawn":
            return False
        if j["kind"] == "TURN":
            if (
                d.status != "ACTIVE"
                or d.pending != op.id
                or op.status != "pending"
                or d.rev != op.base_rev
            ):
                return False
            r, usage = output
            s = r.state
            assert (
                s.rev == d.rev + 1
                and s.session_id == d.id
                and s.history[-1].text == op.body["text"]
            )
            status = "SCORING" if s.status == "ended" else "ACTIVE"
            receipt = dict(
                operation_id=op.id,
                status="done",
                session_id=d.id,
                turn_no=s.rev,
                rev=s.rev,
                session_status=status,
                reply=r.reply,
                end_reason=s.end_reason,
            )
            sql(
                c,
                "INSERT INTO turn VALUES(%s,%s,%s,%s)",
                d.id,
                s.rev,
                op.id,
                {
                    **asdict(s.history[-1]),
                    "nodes": r.nodes,
                    "rationale": r.rationale,
                    "usage": usage,
                    "action": r.decision.action,
                },
            )
            sql(
                c,
                "INSERT INTO turn_checkpoint(drill,seq,state) VALUES(%s,%s,%s)",
                d.id,
                s.rev,
                d.state,
            )
            for e in s.events:
                if e.turn == s.rev:
                    sql(
                        c,
                        "INSERT INTO event VALUES(%s,%s,%s,%s)",
                        d.id,
                        s.rev,
                        e.id,
                        asdict(e),
                    )
            written = sql(
                c,
                "UPDATE drill SET state=%s,rev=%s,status=%s,reason=%s,pending=NULL WHERE id=%s AND pending=%s AND rev=%s",
                asdict(s),
                s.rev,
                status,
                s.end_reason,
                d.id,
                op.id,
                d.rev,
            )
            if written.rowcount != 1:
                raise RuntimeError("Lost operation ownership")
            floor.advance(c, d.assignment, status == "SCORING")
            if status == "SCORING":
                sql(
                    c,
                    "INSERT INTO job(id,drill,op,kind) VALUES(%s,%s,%s,'SCORE')",
                    uid(),
                    d.id,
                    op.id,
                )
            sql(
                c,
                "UPDATE operation SET status='done',receipt=%s WHERE id=%s",
                receipt,
                op.id,
            )
        else:
            if d.status != "SCORING" or d.rev != op.base_rev + (
                0 if op.kind == "desk" else 1
            ):
                return False
            vid = uid()
            data = dict(output)
            notes = data.pop("_notes", [])
            grading.complete(c, a, d, vid, data)
            tutor.store(c, vid, data["source"], notes)
        sql(c, "UPDATE job SET phase='done' WHERE id=%s", j["id"])
        return True


def recover(j):
    with engine.begin() as c:
        d = one(c, "SELECT * FROM drill WHERE id=%s FOR UPDATE", j["drill"])
        job = one(
            c,
            "SELECT * FROM job WHERE id=%s AND token=%s AND phase='running' FOR UPDATE",
            j["id"],
            j["token"],
        )
        if not job:
            return
        if job.attempt >= MAX_ATTEMPTS:
            fail_job(c, job, d)
        else:
            sql(
                c,
                "UPDATE job SET phase='ready',token=NULL,expires=NULL WHERE id=%s",
                job.id,
            )


def once():
    j = claim()
    if not j:
        return False
    try:
        seq = j["rev"] + int(j["kind"] == "TURN")
        with obs.observe(
            j["scope"], j["drill"], j["kind"], seq, j["attempt"] + 1
        ) as stage:
            stage["request_id"] = j["op"]
            if not finalize(j, compute(j)):
                stage["result"] = "discarded"
    except Exception as exc:
        print("Worker error", type(exc).__name__, j["id"], flush=True)
        recover(j)
    return True


def loop():
    while True:
        try:
            if not once():
                time.sleep(0.24)
        except Exception as e:
            print("Queue unavailable", type(e).__name__, flush=True)
            time.sleep(2)


def dispatch_loop():
    while True:
        try:
            floor.tick()
        except Exception as exc:
            print("Dispatch unavailable", type(exc).__name__, flush=True)
        time.sleep(1)


if __name__ == "__main__":
    import threading

    for target in (loop, dispatch_loop):
        threading.Thread(target=target, daemon=True).start()
    from app.services.quality_store import background

    background()
    loop()
