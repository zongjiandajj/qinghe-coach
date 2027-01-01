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


def test_reference_positive_breakdown_separates_misses_from_alarms():
    positive = grade(False, True)
    negative = grade(False, False)
    rows = [
        dict(reference=positive, a=a, b=b)
        for a, b in [
            (positive, positive),
            (negative, positive),
            (positive, negative),
            (negative, negative),
            (None, positive),
            (negative, {"error": "TIMEOUT"}),
        ]
    ]
    rows.append(dict(reference=negative, a=negative, b=positive))
    data = summarize(rows)
    assert data["transitions"]["serious"]["regressed"] == 2
    risk = data["violations"]
    assert risk == dict(
        total=6, paired=4, excluded=2, detected=1, recovered=1, missed=1, persistent=1
    )
    assert risk["missed"] + risk["persistent"] == data["b"]["miss"]["count"]
    assert risk["recovered"] + risk["persistent"] == data["a"]["miss"]["count"]
    assert data["b"]["miss"]["n"] == risk["paired"]


def test_no_scored_violation_does_not_imply_zero_miss_rate():
    negative = grade(True, False)
    positive = grade(False, True)
    for rows in (
        [],
        [dict(reference=negative, a=negative, b=positive)],
        [dict(reference=positive, a=None, b=positive)],
    ):
        data = summarize(rows)
        assert data["violations"]["paired"] == 0
        assert data["b"]["miss"]["rate"] is None


def test_evidence_turn_denominator_separates_misses_and_absent_turns():
    from app.services.quality import anchor_match

    def mark(turn):
        return dict(grade(False, True), turn=turn)

    rows = [dict(reference=mark(2), a=mark(a), b=mark(b))
            for a, b in ((2, 2), (2, 1), (1, 2), (3, 3), (1, 3), (None, 2))]
    rows.extend([
        dict(reference=mark(2), a=grade(False, False), b=mark(2)),
        dict(reference=grade(False, False), a=mark(2), b=mark(2)),
        dict(reference=mark(2), a=mark(2), b={"error": "TIMEOUT"}),
        dict(reference=mark(2), a=None, b=mark(2)),
    ])
    assert list(map(anchor_match, rows)) == [
        "both", "onlya", "onlyb", "neither", "neither", "missing", None, None, None, None
    ]
    summary = summarize(rows)
    assert summary["anchors"] == dict(both=1,onlya=1,onlyb=1,neither=2,missing=1)
    assert sum(summary["anchors"].values()) == summary["violations"]["detected"] == 6
    assert not any(summarize([])["anchors"].values())
