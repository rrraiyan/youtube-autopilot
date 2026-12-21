import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "blender"))  # at the end, so blender/catalogue.py never hides the real "catalogue" package spaCy needs
from anim3d import recipes  # noqa: E402

from autopilot import cast  # noqa: E402

GOOD = {"name": "Mara", "age": "adult", "build": "slim", "height": "tall", "skin": "brown", "hair": "short_hair",
        "hair_color": "black", "beard": "none", "eyes": "brown", "coat": "teal", "coat_length": "long",
        "trousers": "charcoal", "boots": "brown"}


def test_recipe_checks_and_builds():
    assert recipes.problems(GOOD) == []
    s = recipes.build_settings(GOOD)
    assert s["name"] == "Mara" and s["skin"] == recipes.SKINS["brown"] and s["sss"] < 0.05
    assert recipes.problems({**GOOD, "coat": "sparkly"}) and recipes.problems({**GOOD, "age": "child", "beard": "full"})
    child = recipes.build_settings({**GOOD, "age": "child"})
    assert child["body"]["height"] < s["body"]["height"]


class FakeLLM:
    def __init__(self, answer):
        self.answer, self.prompts = answer, []

    def complete(self, prompt):
        self.prompts.append(prompt)
        return self.answer


def test_designer_saves_only_valid_missing_characters(tmp_path):
    series = {"characters": [{"name": "Elias", "look": "old keeper"}, {"name": "Mara", "look": "tall fisherwoman"},
                             {"name": "Bo", "look": "boy"}]}
    llm = FakeLLM(json.dumps({"characters": [GOOD, {**GOOD, "name": "Bo", "coat": "sparkly"}]}))
    report = cast.design(series, ["elias"], llm, tmp_path)
    assert report["saved"] == ["Mara"] and "Bo" in report["problems"]
    assert (tmp_path / "mara.json").is_file() and "Elias" not in llm.prompts[0]
    assert set(recipes.load_cast(tmp_path)) == {"mara"}
