from autopilot.shotcheck import plan_problems


def shot(acts, framing="wide", move="push_in", seconds=4.0, chars=1):
    return {"seconds": seconds, "actions": [{"do": a} for a in acts], "camera": {"framing": framing, "move": move},
            "characters": [{"id": f"c{i}"} for i in range(chars)]}


def test_lifeless_plan_is_flagged():
    shots = [shot(["idle"], framing="close", move="static", seconds=6)] * 4
    text = " ".join(plan_problems(shots))
    assert "nothing moves" in text and "static camera" in text and "open with a wide" in text and "close-ups" in text


def test_directed_plan_passes():
    shots = [shot(["walk_to"], "wide"), shot(["turn_to"], "medium", chars=2), shot(["point"], "full"), shot(["react"], "medium")]
    assert plan_problems(shots) == []
