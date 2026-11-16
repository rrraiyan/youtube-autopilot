import pytest

from autopilot.models import Claim, Script, Section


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
        shorts=[0],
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
