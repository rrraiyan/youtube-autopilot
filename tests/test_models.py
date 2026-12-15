import pytest

from autopilot.models import Claim, Script, Section, Short


def make_script() -> Script:
    return Script(
        topic="t",
        title="Title",
        description="Desc",
        tags=["a", "b"],
        thumbnail_text="Wow",
        sections=[
            Section("one", "q1", [Claim("c", "http://x", "quote")]),
            Section("two", "q2", []),
        ],
        shorts=[Short("one two", "Wow")],  # changed with Step 3: Shorts are objects
    )


def test_script_round_trip():
    s = make_script()
    assert Script.from_dict(s.to_dict()) == s


def test_from_dict_missing_field_raises_valueerror():
    d = make_script().to_dict()
    del d["title"]
    with pytest.raises(ValueError):
        Script.from_dict(d)


def test_narration_joins_sections():
    assert make_script().narration() == "one\n\ntwo"


def test_shorts_from_old_int_list():
    d = make_script().to_dict()
    d["sections"][0]["narration"] = "one two three four five six seven eight"
    d["shorts"] = [0, 1, 9]
    shorts = Script.from_dict(d).shorts
    assert shorts[0] == Short("one two three four five six", "")
    assert shorts[1] == Short("two", "")
    assert shorts[2] == Short("", "")  # out of range: no crash, the limits check reports it
    d["shorts"] = [True]
    with pytest.raises(ValueError):
        Script.from_dict(d)


def test_old_short_opening_is_the_first_sentence_only():
    d = make_script().to_dict()
    d["sections"][0]["narration"] = "Rome fell. Then many more things happened across the long years after."
    d["shorts"] = [0]
    assert Script.from_dict(d).shorts[0].opening.split()[:2] == ["Rome", "fell."]
    assert len(Script.from_dict(d).shorts[0].opening.split()) <= 6


def test_beats_and_concept_round_trip_and_old_scripts_load():
    from autopilot.models import Concept
    s = make_script()
    s.sections[0].beats = [{"type": "counter", "value": 2000, "quote": "about 2,000 years"}]
    s.concept = Concept("hook", "why?", ["a", "b", "c"])
    assert Script.from_dict(s.to_dict()) == s
    d = make_script().to_dict()
    del d["concept"], d["sections"][0]["beats"]  # a script saved before these fields existed
    assert Script.from_dict(d) == make_script()


def test_beat_with_unknown_type_is_dropped_not_the_script():
    d = make_script().to_dict()
    d["sections"][0]["beats"] = [{"type": "pie_chart"}, {"type": "counter", "value": 3, "quote": "q"}, "junk"]
    assert [b["type"] for b in Script.from_dict(d).sections[0].beats] == ["counter"]
