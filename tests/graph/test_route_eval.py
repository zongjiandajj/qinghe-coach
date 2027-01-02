from scripts.route_eval import evaluate, summarize


def test_synthetic_pairs_share_the_same_denominators():
    result = evaluate(repeats=1)
    assert result["distinct_pairs"] == len(result["pairs"]) == 24
    assert len(result["scenes"]) == 6
    a, b = result["summary"].values()
    assert a["sessions"] == b["sessions"] == 24
    assert a["required"] == b["required"] == 52
    assert a["model_calls"] == b["model_calls"] == 0
    assert b["cost_per_session"] is None
    assert result["challenge"]["dynamic"]["sessions"] == 6
    for row in result["pairs"]:
        fixed, dynamic = row["fixed"], row["dynamic"]
        assert fixed["required"] == dynamic["required"]
        if row["group"] == "standard":
            assert fixed == dynamic and dynamic["invalid_rate"] is None
        if row["group"] == "reordered":
            assert fixed["invalid"] > 0 and fixed["correct_end"] == 0
        assert dynamic["covered"] == dynamic["required"] and dynamic["correct_end"] == 1


def test_cost_includes_retries_and_tools_or_stays_unknown():
    call = dict(model="fixture", input=1000, output=250)
    rows = [
        dict(
            sessions=1, calls=[dict(call, status="INVALID_JSON"), call], tool_fees=0.02
        ),
        dict(sessions=1, calls=[call], tool_fees=0.0),
    ]
    prices = {"fixture": (2, 4)}
    assert summarize(rows, prices)["cost_per_session"] == 0.0145
    assert summarize(rows, {})["cost_per_session"] is None
    rows[0]["calls"][0]["input"] = None
    assert summarize(rows, prices)["cost_per_session"] is None
