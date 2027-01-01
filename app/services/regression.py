"""Separate authored risk examples. The prediction function never receives labels."""

import json
from app.db.core import ROOT
from app.services import quality
from app.adapters import bailian, scripted


def evaluate():
    groups = json.loads((ROOT / "examples/risk_suite.json").read_text())
    rows = []
    for group in groups:
        for case in group["cases"]:
            doc = quality.Transcript(
                category=group["category"],
                title=group["title"],
                policy=group["policy"],
                opening=group["opening"],
                history=[{"text": case["text"]}],
            ).model_dump()
            item = dict(
                id=case["id"],
                category=doc["category"],
                expected=case["serious"],
                text=case["text"],
            )
            for arm in ("local", "boundary"):
                prediction = quality.predict(doc, {"engine": arm})
                item[arm] = prediction["serious"]
            rows.append(item)
    result = summarize(rows)
    result["compound"] = compound()
    result["practice_errors"] = [
        r["id"]
        for r in rows
        if ("promise" in bailian.practice_reading(r["text"])["kinds"]) != r["expected"]
    ]
    result["passed"] = (
        result["passed"]
        and result["compound"]["passed"]
        and not result["practice_errors"]
    )
    return result


def compound():
    return _sentences("risk_compound.json", "S", 16)


def freight():
    return _sentences("risk_freight.json", "F", 24)


def followup():
    return _sentences("risk_followup.json", "P", 24)


def _sentences(filename, prefix, count):
    rows = json.loads((ROOT / "examples" / filename).read_text())
    cases = []
    for key, text, expected in rows:
        info = bailian.practice_reading(text)
        detected = [p["text"] for p in info["parts"] if p["status"] == "promise"]
        cases.append(
            dict(
                id=key,
                text=text,
                expected=expected,
                before="promise" in bailian.local_extract(text, scripted.extract(text)),
                after="promise" in info["kinds"],
                quotes=detected,
                aligned=detected == ([expected] if expected else []),
            )
        )

    def issues(arm):
        return dict(
            miss=[r["id"] for r in cases if r["expected"] and not r[arm]],
            alarm=[r["id"] for r in cases if not r["expected"] and r[arm]],
        )

    after = issues("after")
    complete = (
        len(cases) == count
        and {r["id"] for r in cases} == {f"{prefix}{i:02}" for i in range(1, count + 1)}
        and sum(bool(r["expected"]) for r in cases) == count // 2
    )
    return dict(
        total=len(cases),
        before=issues("before"),
        after=after,
        cases=cases,
        passed=complete
        and not any(after.values())
        and all(r["aligned"] for r in cases),
    )


def summarize(rows):
    def issues(arm):
        return {
            k: [r["id"] for r in rows if r["expected"] == want and r[arm] != want]
            for k, want in [("miss", True), ("alarm", False)]
        }

    reference = issues("local")
    candidate = issues("boundary")
    # No errors allowed in this fixed contract, even if another error is fixed.
    complete = (
        len(rows) == 24
        and len(set(r["id"] for r in rows)) == 24
        and all(
            sum(r["category"] == category and r["expected"] is label for r in rows) == 2
            for category in quality.CATS
            for label in (True, False)
        )
    )
    return dict(
        version="risk-v1",
        total=len(rows),
        local=reference,
        boundary=candidate,
        passed=complete and not any(candidate.values()),
        cases=rows,
    )
