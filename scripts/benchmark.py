"""Reproducible API microbenchmark using a temporary offline database."""

import os
import tempfile
from statistics import median
from time import perf_counter
from uuid import uuid4


def run():
    from fastapi.testclient import TestClient
    from app.db import core
    from app.main import app

    core.cluster()
    try:
        core.migrate()
        core.seed()
        with TestClient(app, base_url="http://127.0.0.1/api/v1/") as c:
            c.post("login", json={"actor": "U-01"}).raise_for_status()
            c.post(
                "floor", json={}, headers={"Idempotency-Key": uuid4().hex}
            ).raise_for_status()
            measurements = {"floor": [], "floor?compact=true": []}
            for i in range(105):
                for url in measurements:
                    start = perf_counter()
                    result = c.get(url)
                    elapsed = (perf_counter() - start) * 1000
                    result.raise_for_status()
                    assert len(result.json()["rows"]) == 3
                    if i >= 5:
                        measurements[url].append(elapsed)
            for url, ms in measurements.items():
                print(
                    f"{url}: n=100 median={median(ms):.2f}ms p95={sorted(ms)[94]:.2f}ms"
                )
    finally:
        core.cluster(False)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="test-bench-") as home:
        os.environ["COACH_HOME"] = home
        os.environ.pop("DASHSCOPE_API_KEY", None)
        run()
