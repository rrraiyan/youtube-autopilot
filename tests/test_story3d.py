import json

from autopilot.story3d import fallback_shot, plan_shots
from anim3d import spec as shotspec
from fakes import FakeLLM

CAT = {"sets": {"lamp_room": {"camera_front": {}, "centre": {}, "window": {}, "desk": {}, "door": {}},
                "kitchen": {"camera_front": {}, "centre": {}, "table": {}, "chair_1": {}, "stove": {}}},
       "characters": ["elias", "tom"]}
IDS = {"Elias": "elias", "Tom": "tom"}
EP = {"beats": [
    {"narration": "The lamp went dark at midnight.", "shot": {"characters": ["Elias"], "framing": "close", "setting": "lamp room", "mood": "tense"}},
    {"narration": "Tom made tea in the kitchen.", "shot": {"characters": ["Tom", "Elias"], "framing": "wide", "setting": "kitchen", "mood": "warm"}},
]}
MARKS = {n: list(m) for n, m in CAT["sets"].items()}


def test_fallback_shots_always_pass_the_checks():
    for beat, seconds in zip(EP["beats"], (3.0, 4.5)):
        shot = fallback_shot(beat, seconds, IDS, CAT, None)
        assert shotspec.validate(shot, MARKS, {"elias": 1, "tom": 1}) == []
    assert fallback_shot(EP["beats"][1], 4.5, IDS, CAT, None)["set"] == "kitchen"
    assert fallback_shot(EP["beats"][0], 3.0, IDS, CAT, None)["characters"][0]["mood"] == "worried"


def test_unreadable_plan_gives_stand_ins():
    shots, report = plan_shots(EP, [3.0, 4.5], IDS, CAT, FakeLLM(["not json"]))
    assert report["stand_ins"] == 2 and len(shots) == 2
    assert [s["seconds"] for s in shots] == [3.0, 4.5]


def test_good_plan_is_used_and_times_fit_the_beat():
    plan = {"shots": [
        {"set": "lamp_room", "seconds": 9, "characters": [{"id": "elias", "at": "door", "facing": "camera", "mood": "worried"}],
         "actions": [{"who": "elias", "do": "walk_to", "target": "window", "start": 0.0, "end": 8.0}],
         "camera": {"move": "pan_follow", "subject": "elias", "framing": "full", "angle": "front"},
         "events": [{"type": "lightning", "at": 2.0}, {"type": "lightning", "at": 7.0}]},
        {"set": "kitchen", "characters": [{"id": "tom", "at": "nowhere"}], "actions": [], "camera": {}},
    ]}
    shots, report = plan_shots(EP, [3.0, 4.5], IDS, CAT, FakeLLM([json.dumps(plan)]))
    assert report["planned"] == 1 and report["stand_ins"] == 1
    assert shots[0]["seconds"] == 3.0 and shots[0]["actions"][0]["end"] == 3.0
    assert [e["at"] for e in shots[0]["events"]] == [2.0]
    assert report["problems"][0]["beat"] == 2


def test_props_are_checked():
    import sys
    from pathlib import Path
    sys.path.append(str(Path(__file__).resolve().parents[1] / "blender"))  # at the end, so blender/catalogue.py never hides the real "catalogue" package spaCy needs
    from anim3d import spec
    shot = {"set": "kitchen", "seconds": 2.0, "characters": [{"id": "elias", "at": "centre"}], "actions": [],
            "camera": {"move": "static"}, "events": [], "props": [{"kind": "logbook", "at": "table"}]}
    marks = {"kitchen": ["centre", "table"]}
    assert spec.validate(shot, marks, {"elias": 1}) == []
    shot["props"] = [{"kind": "spaceship", "at": "table"}, {"kind": "key", "at": "moon"}]
    text = " ".join(spec.validate(shot, marks, {"elias": 1}))
    assert "kind must be one of" in text and "not a mark" in text
