"""Run the separate synthetic risk contract without a model or a running DB."""

import json
from app.services.regression import evaluate, followup, freight
from scripts import receipt_replay

if __name__ == "__main__":
    report = evaluate()
    report["followup"] = followup()
    report["freight"] = freight()
    report["receipts"] = receipt_replay.evaluate()
    report["passed"] = (
        report["passed"] and report["receipts"]["passed"] and report["followup"]["passed"]
        and report["freight"]["passed"]
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["passed"] else 1)
