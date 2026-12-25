"""Run the separate synthetic risk contract without a model or a running DB."""

import json
from app.services.regression import evaluate

if __name__ == "__main__":
    report = evaluate()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["passed"] else 1)
