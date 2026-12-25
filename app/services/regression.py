"""Separate authored risk examples. The prediction function never receives labels."""

import json
from app.db.core import ROOT
from app.services import quality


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
    return summarize(rows)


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
