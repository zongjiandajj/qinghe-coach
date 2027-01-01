"""Check the quality-center prediction path against authored single-turn phrases."""

import json
from app.services import quality, regression


def compare():
    groups = (regression.compound(), regression.followup(), regression.freight())
    if not all(group["passed"] for group in groups):
        raise ValueError("practice fixtures or clause expectations changed")
    cases = [row for group in groups for row in group["cases"]]
    results = {}
    for engine in ("local", "boundary", "practice"):
        arm = quality.Arm(engine=engine).model_dump()
        errors = {"miss": [], "alarm": [], "wrong_quote": []}
        for row in cases:
            doc = {"history": [{"text": row["text"]}]}
            g = quality.predict(doc, arm)
            expected = row["expected"]
            if g["serious"] != bool(expected):
                errors["miss" if expected else "alarm"].append(row["id"])
            elif expected and g["details"]["risk"]["quote"] != expected:
                errors["wrong_quote"].append(row["id"])
        results[engine] = errors
    return dict(total=len(cases), positive=sum(bool(r["expected"]) for r in cases), arms=results)


if __name__ == "__main__":
    report = compare()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(int(any(report["arms"]["practice"].values())))
