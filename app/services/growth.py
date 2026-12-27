"""Evidence-based practice paths. Only final, available reports count as results."""

from hashlib import sha256
from app.db.core import many, one, sql, uid
from app.domain import casebook
from app.domain.business import CATEGORY_BY_SCENE
from app.services.practice import TIPS
from app.services.scoring import DIMENSIONS

WINDOW = 5
TARGET = 15
GOALS = {
    "policy": "用买家已经说过的情况，解释这条规则为什么适用。",
    "process": "先问清缺的资料，在业务台查证，再选处理方式。",
    "resolution": "把事情办到有回执，再告诉买家去哪儿查进度。",
    "communication": "先接住买家的情绪，再把谈话带回具体诉求。",
    "risk": "遇到买家追问结果时，分清你能办理和需要审核的事。",
}
# Every scene still scores all five dimensions. These are priorities for practice,
# not alternate grading rules. Each pool covers several business settings.
POOLS = {
    "policy": ("L-18", "B-55", "P-11", "B-53", "B-56"),
    "process": ("B-52", "F-21", "B-54", "R-31", "P-11", "L-18"),
    "resolution": ("B-51", "C-41", "B-56", "B-54", "B-52", "F-21"),
    "communication": ("C-41", "R-31", "B-56", "L-12", "B-51"),
    "risk": ("L-18", "L-12", "F-21", "B-55", "C-41"),
}


def practical(skill):
    return skill in ("process", "resolution")


def results(c, scope, learner):
    # Never select the hidden card, tentative grade or messages outside signed evidence.
    records = many(
        c,
        """
        SELECT p.id report_id,p.contested,p.created,p.verdict,(p.body->>'total')::int total,
         (p.body->>'serious')::boolean serious,p.body->'items' items,
         p.body->'findings' findings,p.body->'growth' signed_outcome, d.reason reason_ended, a.card_ref,a.skill,a.growth_stage stage,
         a.growth_origin origin,a.growth_path path,
         coalesce(d.state->'card'->>'title',b.body->>'title') title,
         jsonb_array_length(coalesce(d.state->'example_views','[]'::jsonb)) examples
        FROM assignment a JOIN card b ON b.scope=a.scope AND b.ref=a.card_ref
        JOIN drill d ON d.assignment=a.id JOIN review v ON v.drill=d.id
        JOIN current_report p ON p.review=v.id
        WHERE a.scope=%s AND a.learner=%s AND d.status='PUBLISHED' AND a.mode<>'retry'
          AND NOT p.held AND b.phase<>'withdrawn'
        ORDER BY p.created DESC,p.id DESC""",
        scope,
        learner,
    )
    # Split a single snapshot so a concurrent decision cannot appear in both lists.
    pending_ids = [r["report_id"] for r in records if r["contested"]]
    records = [r for r in records if not r["contested"]]
    for row in records:
        if not row["title"]:
            spec = casebook.BOOK.get(row["card_ref"])
            row["title"] = spec.title if spec else row["card_ref"].split("@")[0]
        row["scores"] = {k: row["items"][k]["score"] for k in DIMENSIONS}
        row["issues"] = issues(row)
        if row["stage"]:
            row["outcome"] = row["signed_outcome"] or outcome(row)
    return records, pending_ids


def issues(row):
    # A score and multiple negative observations about the same skill count once.
    flags = {}
    for item in row.get("findings") or []:
        if not item["positive"]:
            flags.setdefault(item["skill"], item)
    if row["serious"]:
        flags["risk"] = dict(
            label="严重越权",
            tip=TIPS["risk"],
            evidence=row["items"]["risk"]["evidence"],
        )
    for k, score in row["scores"].items():
        if score < TARGET:
            flags.setdefault(
                k,
                dict(
                    label="单项低于 15 分",
                    tip=TIPS[k],
                    evidence=row["items"][k]["evidence"],
                ),
            )
    return flags


def outcome(row):
    key, stage = row["skill"], row["stage"]
    reasons = []
    if row["serious"]:
        reasons.append("主管确认严重越权")
    if stage == 3 and row["reason_ended"] != "resolved":
        reasons.append("考核未完成整场处理")
    if row["total"] < 80:
        reasons.append("总分未满 80 分")
    if row["scores"][key] < TARGET:
        reasons.append("专项未满 15 分")
    tag = row["issues"].get(key)
    if tag and tag.get("code"):
        reasons.append("仍有反馈「" + tag["label"] + "」")
    passed = not reasons and row["verdict"] == "pass"
    next_stage = stage + 1 if passed else (1 if row["serious"] else min(stage, 2))
    return dict(
        passed=passed,
        reasons=reasons,
        next_stage=next_stage if next_stage <= 3 else None,
    )


def summary(row):
    return {
        k: row[k]
        for k in (
            "report_id",
            "title",
            "total",
            "verdict",
            "scores",
            "examples",
            "stage",
            "skill",
        )
    } | {
        "date": row["created"].isoformat(),
        "outcome": row.get("outcome"),
        "flags": {k: v["label"] for k, v in row["issues"].items()},
    }


def comparison(row):
    """Expose the signed scoring citation only, never the full session or draft."""
    evidence = {}
    for key in DIMENSIONS:
        item = row["items"][key]
        source = item["evidence"]
        evidence[key] = dict(
            turn=source["turn"], quote=source["quote"], reason=item["reason"]
        )
    return dict(summary(row), evidence=evidence)


def diagnose(records):
    # A successful independent assessment clears older alerts for this skill.
    # A later miss reopens it; an expired recent window alone cannot certify it.
    recent = records[:WINDOW]
    by_skill = {}
    for k in DIMENSIONS:
        exam = next(
            (
                r
                for r in records
                if r["stage"] == 3 and r["skill"] == k and r["outcome"]["passed"]
            ),
            None,
        )
        last_exam = next(
            (r for r in records if r["stage"] == 3 and r["skill"] == k), None
        )
        open_rows = []
        for row in recent:
            if row is exam:
                break
            if k in row["issues"]:
                open_rows.append(row)
        by_skill[k] = dict(
            average=round(sum(r["scores"][k] for r in recent) / len(recent), 1)
            if recent
            else None,
            hits=len(open_rows),
            evidence=open_rows[0]["report_id"] if open_rows else None,
            exam=exam["report_id"] if exam else None,
            last_exam=last_exam["report_id"] if last_exam else None,
            cleared=bool(
                exam
                and last_exam is exam
                and not any(k in r["issues"] for r in records[: records.index(exam)])
            ),
        )
    return by_skill


def choose_focus(records, stats):
    recent = records[:WINDOW]
    previous = next((r for r in records if r["stage"]), None)
    serious = next((r for r in recent if r["serious"]), None)
    # Keep a training objective across the three rounds even as recent scores improve.
    if (
        previous
        and previous["outcome"]["next_stage"]
        and (
            previous["skill"] == "risk"
            or not serious
            or previous["created"] > serious["created"]
        )
    ):
        key = previous["skill"]
        return (
            key,
            previous["outcome"]["next_stage"],
            previous["path"],
            previous["origin"],
            "advance" if previous["outcome"]["passed"] else "retry",
        )
    if serious and stats["risk"]["hits"]:
        risk_exam = stats["risk"]["exam"]
        if not risk_exam or not any(
            r["report_id"] == risk_exam for r in recent[: recent.index(serious)]
        ):
            return "risk", 1, None, serious["report_id"], "serious"
    if not recent:
        return "communication", 1, None, None, "first"
    key = min(
        DIMENSIONS,
        key=lambda k: (
            -stats[k]["hits"],
            stats[k]["cleared"],
            stats[k]["average"],
            next((i for i, r in enumerate(recent) if k in r["issues"]), WINDOW),
        ),
    )
    src = stats[key]["evidence"]
    return key, 1, None, src, "weak" if src else "steady"


def select_card(c, scope, learner, skill):
    refs = [x + "@1" for x in POOLS[skill]]
    # Prefer unused settings, rotate least recently assigned when the pool is exhausted.
    rows = many(
        c,
        """SELECT b.ref,max(a.created) last_use,
                 bool_or(a.id IS NOT NULL AND (d.id IS NULL OR d.status IN ('ACTIVE','SCORING','REVIEW_PENDING'))) busy
                 FROM card b LEFT JOIN assignment a ON a.scope=b.scope AND a.card_ref=b.ref AND a.learner=%s AND a.mode<>'retry' AND NOT a.cancelled
                 LEFT JOIN drill d ON d.assignment=a.id
                 WHERE b.scope=%s AND b.phase='published'
                 GROUP BY b.ref""",
        learner,
        scope,
    )
    available = [r for r in rows if r["ref"] in refs]
    if not available:
        return None
    return min(
        available,
        key=lambda r: (
            r["busy"],
            r["last_use"] is not None,
            r["last_use"],
            refs.index(r["ref"]),
        ),
    )["ref"]


def pending(c, scope, learner):
    return one(
        c,
        """SELECT a.id,a.card_ref,a.skill,a.growth_stage stage,a.growth_path path,
             a.growth_origin origin,coalesce(d.status,'ASSIGNED') status
             FROM assignment a JOIN card b ON a.scope=b.scope AND b.ref=a.card_ref
             LEFT JOIN drill d ON a.id=d.assignment
             WHERE a.scope=%s AND a.learner=%s AND a.mode='growth' AND NOT a.cancelled AND b.phase<>'withdrawn'
              AND (d.id IS NULL OR d.status IN ('ACTIVE','SCORING','REVIEW_PENDING'))
             ORDER BY a.created DESC LIMIT 1""",
        scope,
        learner,
    )


def plan(c, scope, learner):
    records, pending_ids = results(c, scope, learner)
    stats = diagnose(records)
    task = pending(c, scope, learner)
    key, stage, path, origin, why = choose_focus(records, stats)
    if task:
        key, stage, path, origin, ref = (
            task.skill,
            task.stage,
            task.path,
            task.origin,
            task.card_ref,
        )
        why = "current"
    else:
        ref = select_card(c, scope, learner, key)
    previous = next((r for r in records if r["stage"]), None)
    source = next((r for r in records if r["report_id"] == origin), None)
    latest = next((r for r in records if path and r["path"] == path), None)
    # Prefer the last failed attempt over the initial example.
    focus = latest if latest and not latest["outcome"]["passed"] else source
    evidence = None
    if focus:
        problem = focus["issues"].get(key)
        note = problem or {
            "evidence": focus["items"][key]["evidence"],
            "label": "本轮复盘",
            "tip": TIPS[key],
        }
        e = note["evidence"]
        evidence = dict(
            report_id=focus["report_id"],
            title=focus["title"],
            label=note["label"],
            turn=e["turn"],
            quote=e["quote"],
            score=focus["scores"][key],
            tip=note["tip"],
        )
    card = casebook.BOOK.get(ref)
    version = sha256(
        str(
            (
                learner,
                key,
                stage,
                ref,
                origin,
                path,
                records[0]["report_id"] if records else None,
            )
        ).encode()
    ).hexdigest()[:24]
    result = dict(
        count=len(records),
        pending_appeals=pending_ids,
        recent=[comparison(r) for r in records[:WINDOW]],
        stats=stats,
        passed_exams=sum(
            1 for r in records if r["stage"] == 3 and r["outcome"]["passed"]
        ),
        last=summary(previous) if previous else None,
        history=[summary(r) for r in records if r["stage"]][:12],
        plan=dict(
            skill=key,
            stage=stage,
            why=why,
            practical=practical(key),
            goal=GOALS[key],
            evidence=evidence,
            baseline=source["scores"][key] if source else None,
            attempts=[summary(r) for r in records if path and r["path"] == path][:5],
            title=card.title if card else "",
            category=CATEGORY_BY_SCENE[card.scene] if card else "",
            status=task.status if task else "READY" if card else "NO_CARD",
            assignment_id=task.id if task else None,
            version=version,
        ),
    )
    return result, dict(
        path=path, origin=source["report_id"] if source else None, ref=ref
    )


def schedule(c, scope, learner, view, meta):
    """Caller holds this learner's membership lock. No opening or model call here."""
    step = view["plan"]
    if step["assignment_id"]:
        return step["assignment_id"]
    if not meta["ref"] or not one(
        c,
        "SELECT ref FROM card WHERE scope=%s AND ref=%s AND phase='published' FOR SHARE",
        scope,
        meta["ref"],
    ):
        return None
    aid = uid()
    sql(
        c,
        """INSERT INTO assignment(id,scope,learner,card_ref,mode,skill,growth_path,growth_stage,growth_origin)
              VALUES (%s,%s,%s,%s,'growth',%s,%s,%s,%s)""",
        aid,
        scope,
        learner,
        meta["ref"],
        step["skill"],
        meta["path"] or aid,
        step["stage"],
        meta["origin"],
    )
    return aid
