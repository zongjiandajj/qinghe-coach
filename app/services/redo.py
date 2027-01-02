"""Restore the conversation just BEFORE the selected reply. Never regenerate its prefix."""

from dataclasses import asdict, replace
from copy import deepcopy
from uuid import uuid4

from app.db.core import one, many, sql, uid
from app.domain import customer, desk, casebook
from app.domain.t02 import DISCLOSURES, public_summary, record_events
from app.graph.runner import start_session
from app.services import growth
from app.services.scoring import restore, DIMENSIONS, valid


def legacy(state, turns, turn):
    # Only earlier actions are evidence of a disclosure. Never use the final disclosed set.
    s = start_session(state.card, scope=state.bound_scope)[0]
    s = replace(
        s,
        session_id=state.session_id,
        opening=state.opening,
        opening_usage=state.opening_usage,
        persona=state.persona,
        pressure=2
        if state.persona == "hurried" or state.card["scene"] == "投诉"
        else 1,
        intensity=state.intensity,
        practical=state.practical,
        assisted=state.assisted,
    )
    for i, h in enumerate(state.history[: turn - 1], 1):
        body = turns[i - 1]["body"]
        if (body["turn"], body["text"], body["reply"]) != (
            i,
            h.text,
            h.reply,
        ) or not h.reply:
            raise ValueError("PREFIX_MISSING")
        prior = [e for e in state.events if e.turn == i]
        s = record_events(replace(s, candidates=[e.kind for e in prior]), h.text)
        s.events = [e for e in state.events if e.turn <= i]
        action = body["action"]
        if action.startswith("GIVE_"):
            rules = [
                r
                for r in s.card["disclosures"]
                if r["action"] == action
                and r["when"] in s.candidates
                and len(r["allow"]) == 1
                and DISCLOSURES.get(r["when"]) == (action, r["allow"][0])
            ]
            if len(rules) != 1:
                raise ValueError("PREFIX_MISSING")
            s.disclosed = list(dict.fromkeys(s.disclosed + rules[0]["allow"]))
        if action == "VERIFY":
            s.probe = customer.probe_topic(s)
        s.rev = i
        s.history.append(h)
        s.no_progress_count = (
            0
            if action.startswith("GIVE_") or any(e.ref_event_id for e in prior)
            else s.no_progress_count + 1
        )
    s.reactions = [x for x in state.reactions if x.get("turn", turn) < turn]
    if s.reactions and s.reactions[-1].get("after") in customer.MOODS:
        s.pressure = customer.MOODS.index(s.reactions[-1]["after"])
    s.progress_log = [x for x in state.progress_log if x["turn"] < turn]
    if s.progress_log:
        s.no_progress_count = s.progress_log[-1]["count"]
    s.pauses = [x for x in state.pauses if x["turn"] < turn and x["action"] == "resume"]
    s.bonus = 3 if s.pauses else 0
    s.operations = [x for x in state.operations if x["turn"] < turn]
    for x in s.operations:
        field = {"lookup": desk.SPECIAL, "logistics": desk.LOGISTICS}.get(
            x["kind"], {}
        ).get(s.card["card_ref"])
        if field and field not in s.disclosed:
            s.disclosed.append(field)
    if any(
        x["turn"] == s.rev and x.get("kind") not in {"receive", "feedback"}
        for x in s.pauses + s.operations
    ):
        s.no_progress_count = 0
    return s


def before(state, turns, turn, snapshot=None):
    """Reject a damaged checkpoint. Only a missing row permits legacy recovery."""
    try:
        return _before(state, turns, turn, snapshot)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("PREFIX_MISSING") from exc


def _before(state, turns, turn, snapshot):
    if turn < 1 or turn > state.rev or len(turns) < turn - 1:
        raise ValueError("PREFIX_MISSING")
    prefix = legacy(state, turns, turn)
    s = prefix if snapshot is None else restore(deepcopy(snapshot))
    if (
        s.session_id != state.session_id
        or s.status != "active"
        or s.rev != turn - 1
        or s.card != state.card
        or s.practical != state.practical
        or s.assisted != state.assisted
        or s.persona != state.persona
        or s.intensity != state.intensity
        or s.opening != state.opening
        or s.operations != prefix.operations
        or s.pauses != prefix.pauses
        or s.bonus != prefix.bonus
        or s.progress_log != prefix.progress_log
        or s.reactions != prefix.reactions
        or sorted(s.disclosed) != sorted(prefix.disclosed)
        or s.history != state.history[: turn - 1]
        or s.events != [e for e in state.events if e.turn < turn]
        or (s.rev and not valid(s))
        or any(x["turn"] >= turn for x in s.operations + s.pauses)
        or any(
            not all(t["body"][k] == getattr(h, k) for k in ("turn", "text", "reply"))
            for t, h in zip(turns, s.history)
        )
    ):
        raise ValueError("PREFIX_MISSING")
    s.role_summary = public_summary(s)
    return s


def create(c, a, report, turn):
    origin = one(c, "SELECT * FROM drill WHERE id=%s", a.sid)
    if origin.status != "PUBLISHED" or a.mode == "retry" or not 1 <= turn <= origin.rev:
        raise ValueError("INVALID_RETRY")
    existing = one(
        c,
        """SELECT a.id,d.id sid FROM assignment a JOIN drill d ON d.assignment=a.id
            WHERE a.learner=%s AND a.scope=%s AND a.retry_report=%s AND a.retry_turn=%s
            AND d.status IN ('ACTIVE','SCORING','REVIEW_PENDING') LIMIT 1""",
        a.learner,
        a.scope,
        report,
        turn,
    )
    if existing:
        return dict(assignment_id=existing.id, session_id=existing.sid), 200
    prefix = many(
        c,
        "SELECT seq,body FROM turn WHERE drill=%s AND seq<%s ORDER BY seq",
        a.sid,
        turn,
    )
    snapshot = one(
        c, "SELECT state FROM turn_checkpoint WHERE drill=%s AND seq=%s", a.sid, turn
    )
    s = before(
        restore(origin.state), prefix, turn, snapshot.state if snapshot else None
    )
    sid = uuid4().hex
    s = replace(
        s,
        session_id=sid,
        events=[replace(e, session_id=sid) for e in s.events],
        example_views=[],
        assisted=True,
    )
    aid = uid()
    sql(
        c,
        """INSERT INTO assignment(id,scope,learner,card_ref,mode,retry_report,retry_turn)
         VALUES (%s,%s,%s,%s,'retry',%s,%s)""",
        aid,
        a.scope,
        a.learner,
        a.card_ref,
        report,
        turn,
    )
    sql(
        c,
        "INSERT INTO drill(id,assignment,state,rev) VALUES(%s,%s,%s,%s)",
        sid,
        aid,
        asdict(s),
        s.rev,
    )
    # Prefix messages have no write receipt in the branch and must not be submitted again.
    for t in prefix:
        sql(
            c,
            "INSERT INTO turn(drill,seq,body) VALUES(%s,%s,%s)",
            sid,
            t["seq"],
            t["body"],
        )
    for e in s.events:
        sql(c, "INSERT INTO event VALUES(%s,%s,%s,%s)", sid, e.turn, e.id, asdict(e))
    return dict(assignment_id=aid, session_id=sid), 201


def origin(c, a):
    if not a.retry_report:
        return None
    row = one(
        c,
        """SELECT p.body,d.state->'history' AS messages FROM current_report p JOIN review v ON v.id=p.review
       JOIN drill d ON d.id=v.drill JOIN assignment a ON a.id=d.assignment
       WHERE p.id=%s AND NOT p.held AND a.scope=%s AND a.learner=%s""",
        a.retry_report,
        a.scope,
        a.learner,
    )
    if not row:
        return None
    return dict(
        turn=a.retry_turn,
        original=row.messages[a.retry_turn - 1]["text"],
        report_id=a.retry_report,
        total=row.body["total"],
        scores={k: x["score"] for k, x in row.body["items"].items()},
        serious=row.body["serious"],
    )


def notebook(c, u):
    # Publish and withdraw use the same visibility rules as the growth page.
    rows = many(
        c,
        """SELECT p.id,p.created,p.body,a.card_ref,d.state->'card'->>'title' AS title,
                    d.state->'history' AS history FROM current_report p JOIN review v ON v.id=p.review
       JOIN drill d ON d.id=v.drill JOIN assignment a ON a.id=d.assignment JOIN card b ON b.scope=a.scope AND b.ref=a.card_ref
       WHERE a.learner=%s AND a.scope=%s AND d.status='PUBLISHED' AND b.phase<>'withdrawn'
         AND NOT p.held AND a.mode<>'retry' ORDER BY p.created DESC""",
        u.id,
        u.scope,
    )
    attempts = many(
        c,
        """SELECT a.retry_report origin,a.retry_turn seq,a.id,d.status,d.reason,p.id result,p.body
       FROM assignment a JOIN drill d ON d.assignment=a.id LEFT JOIN review v ON v.drill=d.id
       LEFT JOIN current_report p ON p.review=v.id AND NOT p.held WHERE a.learner=%s AND a.scope=%s AND a.mode='retry'
       AND d.status NOT IN ('EXITED','HELD') ORDER BY a.created DESC""",
        u.id,
        u.scope,
    )
    index = {}
    for r in attempts:
        index.setdefault((r["origin"], r["seq"]), r)
    entries = []
    for row in rows:
        b = row["body"]
        scores = {k: b["items"][k]["score"] for k in DIMENSIONS}
        # Keep different findings on the same turn. Deduplicate score vs tag for a skill.
        flags = growth.issues(dict(b, scores=scores))
        findings = [x for x in b.get("findings", []) if not x["positive"]]
        for k, item in flags.items():
            if not item.get("code"):
                findings.append(dict(item, skill=k))
        for f in findings:
            k = f["skill"]
            n = f["evidence"]["turn"]
            retry = index.get((row["id"], n))
            mark = None
            status = "new"
            if retry:
                status = retry["status"]
                if retry["body"]:
                    data = retry["body"]
                    after = {name: it["score"] for name, it in data["items"].items()}
                    mark = after[k]
                    clear = (
                        k not in growth.issues(dict(data, scores=after))
                        and not data["serious"]
                        and retry["reason"] == "resolved"
                    )
                    status = "fixed" if clear else "again"
            spec = casebook.BOOK.get(row["card_ref"])
            entries.append(
                dict(
                    report_id=row["id"],
                    title=row["title"] or (spec.title if spec else row["card_ref"]),
                    skill=k,
                    turn=n,
                    label=f["label"],
                    tip=f["tip"],
                    quote=row["history"][n - 1]["text"],
                    before=scores[k],
                    after=mark,
                    status=status,
                    assignment_id=retry["id"] if retry else None,
                    result=retry["result"] if retry else None,
                )
            )
    return entries
