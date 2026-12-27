from app.services.quality import DIMENSIONS, movement, summarize


def grade(passed, serious, points=15):
    return dict(
        passed=passed,
        serious=serious,
        scores={key: points for key in DIMENSIONS},
    )


def test_improved_verdict_may_hide_a_new_serious_alarm():
    row = dict(
        reference=grade(False, False),
        a=grade(True, False),
        b=grade(False, True),
    )
    # This intentionally isolates the two binary decisions in the reducer.
    assert movement(row) == {"passed": "fixed", "serious": "regressed"}
    metrics = summarize([row])
    assert metrics["fixed"] == metrics["new"] == 0
    assert metrics["transitions"]["passed"]["delta"] == 1
    assert metrics["transitions"]["serious"]["delta"] == -1


def test_ties_errors_and_missing_arms_have_distinct_denominators():
    ref = grade(True, False)
    wrong = grade(False, True)
    pairs = [
        (ref, wrong),
        (wrong, ref),
        (wrong, wrong),
        (ref, grade(True, False, 20)),
        (ref, None),
        ({"error": "TIMEOUT"}, ref),
        (None, {"error": "RATE_LIMIT"}),
    ]
    rows = [dict(reference=ref, a=a, b=b) for a, b in pairs]
    data = summarize(rows)
    assert data["paired"] == 4 and data["total"] == 7
    assert data["excluded"] == {"missing": 1, "error": 2}
    for item in data["transitions"].values():
        assert item == dict(consistent=1, fixed=1, regressed=1, wrong=1, delta=0)
    assert movement(rows[-1]) == {"excluded": "error"}
    assert movement(rows[-3]) == {"excluded": "missing"}
    assert summarize([])["transitions"]["passed"]["delta"] is None
