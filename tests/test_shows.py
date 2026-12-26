import json
from pathlib import Path

import pytest
from PIL import Image

from autopilot import writers_room as wr
from autopilot.shows import create, paint
from autopilot.shows.show import load
from autopilot.sitcom import director, logic


def test_bangla_comedy_keeps_its_exact_prompts():
    s = load("series/bangla-comedy")
    assert s.art == "rig" and s.genre == "comedy"
    assert wr.profile_for(s)["writer"] is wr.WRITER and wr.profile_for(s)["judges"] is wr.JUDGES
    assert logic.prompt_text(s) is logic.PROMPT and director.prompt_text(s) is director.PROMPT


@pytest.mark.parametrize("g,judge", [("horror", "dread"), ("thriller", "suspense"), ("psychological", "unease"), ("drama", "heart")])
def test_each_genre_gets_its_own_judge_and_no_comedy_words(tmp_path, g, judge):
    s = create.Show(tmp_path / "x", name="X", genre=g, language="english", lead="Rafi", art="painted")
    s.faces = s.profile["faces"]
    prof = wr.profile_for(s)
    assert judge in prof["judges"] and "humour" not in prof["judges"] and "dialogue" in prof["judges"]
    filled = prof["writer"].format(bible="B", brief="b", schema=prof["schema"], expressions=prof["expressions"], poses=wr.POSES,
                                   camera=wr.CAMERA, min_w=1, max_w=2, **prof["fill"])
    assert "Rafi wants one thing" in filled and "laugh" not in filled.lower() and "Tahsin" not in filled
    assert "joke" not in logic.prompt_text(s).split("Fix each hole")[1].split("Hard limits")[0]
    assert "Tahsin" not in director.prompt_text(s) and "sitcom" not in director.prompt_text(s)


def test_english_show_skips_the_bangla_share_check():
    ep = {"title": "t", "logline": "l", "scenes": [{"place": "p", "lines": [{"who": "Rafi", "text": "hello " * 260, "expression": "scared", "pose": "down", "camera": "wide"}]}]}
    prof = {"expressions": ["scared"], "bangla": False}
    assert not [p for p in wr.validate(ep, ["Rafi"], prof) if "Bangla" in p]


ANSWER = {"lead": "rafi", "look": "dark ink",
          "bible": "## Format\nx\n## Story\nRafi wants out.\n## Cast\n**Rafi** (Rafi bhai): guard.\n**Mina**: nurse.\n"
                   "## Places\n- **gate**: a factory gate at night\n- **ward**: a hospital ward\n## Never\ngore",
          "characters": [{"key": "rafi", "name": "Rafi", "aliases": ["Rafi"], "look": "thin guard", "voice": "Puck", "style": "[nervous]", "height": 1400},
                         {"key": "mina", "name": "Mina", "aliases": ["Mina"], "look": "nurse", "voice": "Kore", "style": "[calm]", "height": 1330}]}


class FakeLLM:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def complete(self, prompt):
        self.calls += 1
        return json.dumps(self.answers.pop(0))


def test_create_writes_a_whole_show_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bad = dict(ANSWER, characters=[dict(ANSWER["characters"][0], voice="Nobody")])
    s = create.create(FakeLLM(bad, ANSWER), "night-guard", "Night Guard", "horror", "english", "A guard sees things", "Rafi")
    again = load("series/night-guard")
    assert again.genre == "horror" and again.lead == "Rafi" and again.art == "painted"
    cast = json.loads(s.cast.read_text(encoding="utf-8"))
    assert cast["characters"]["rafi"]["art"] == "characters/rafi" and cast["characters"]["mina"]["voice"] == "Kore"
    assert wr.cast_names(s.bible.read_text(encoding="utf-8")) == ["Rafi", "Mina"]
    with pytest.raises(ValueError):
        create.create(FakeLLM(ANSWER), "night-guard", "N", "horror", "english", "p", "c")


def picture(colour, size=(300, 600)):
    import io
    im = Image.new("RGB", size, (200, 200, 200))
    from PIL import ImageDraw
    ImageDraw.Draw(im).rectangle((100, 100, 200, 560), fill=colour)
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue()


class FakePainter:
    def __init__(self, colours):
        self.colours, self.prompts, self.refs = list(colours), [], []

    def paint(self, prompt, w, h, seed, refs=()):
        self.prompts.append(prompt)
        self.refs.append(len(refs))
        return picture(self.colours.pop(0))


def test_faces_are_drawn_from_the_master_and_drifted_ones_repainted(tmp_path):
    p = FakePainter([(20, 40, 120), (200, 30, 30), (25, 42, 118)])  # master blue, a red drift, then blue again
    faces = paint.paint_character(p, tmp_path, "rafi", "guard", "ink", ["neutral", "scared"], log=lambda m: None)
    assert set(faces) == {"neutral", "scared"}
    assert p.refs == [0, 1, 1]  # the master is the reference for every face
    scared = Image.open(faces["scared"])
    assert scared.mode == "RGBA" and scared.width < 140  # backdrop cut away, trimmed to the figure
    assert paint.paint_character(FakePainter([]), tmp_path, "rafi", "guard", "ink", ["neutral", "scared"], log=lambda m: None)


def test_places_share_the_first_place_as_style_reference(tmp_path):
    p = FakePainter([(10, 10, 10), (10, 10, 10)])
    paint.paint_place(p, tmp_path, "gate", "factory gate", "ink", log=lambda m: None)
    paint.paint_place(p, tmp_path, "ward", "hospital ward", "ink", log=lambda m: None)
    assert p.refs == [0, 1]


def test_auto_staging_spreads_the_speakers(tmp_path):
    Image.new("RGB", (3000, 1920)).save(tmp_path / "gate.jpg")
    ep = {"scenes": [{"place": "gate", "lines": [{"who": "Rafi"}, {"who": "Mina"}, {"who": "Rafi"}]}]}
    st = paint.auto_staging(ep, tmp_path)["scenes"][0]
    assert st["start"] == ["rafi", "mina"] and st["x"]["rafi"] < st["x"]["mina"]


def test_auto_staging_lets_people_come_and_go(tmp_path):
    Image.new("RGB", (3000, 1920)).save(tmp_path / "gate.jpg")
    ep = {"scenes": [{"place": "gate", "start": ["Rafi"], "lines": [{"who": "Rafi"}, {"who": "Boss", "offscreen": True}, {"who": "Mina", "enter": ["Mina"], "exit": ["Rafi"]}]},
                     {"place": "gate", "start": ["Mina"], "lines": [{"who": "Mina"}, {"who": "Rafi", "enter": ["Rafi"]}]}]}
    a, b = paint.auto_staging(ep, tmp_path)["scenes"]
    assert a["start"] == ["rafi"] and a["enter"] == {"2": ["mina"]} and a["exit"] == {"2": ["rafi"]}
    assert list(a["x"]) == ["mina", "rafi"] and a["x"]["mina"] < a["x"]["rafi"]  # by the door; a voice from outside gets no spot
    assert b["enter"] == {"4": ["rafi"]}  # numbered through the whole episode


def test_ideas_the_show_cannot_draw_go_back():
    from autopilot.shows import ideas
    s, bad = load("series/bangla-comedy"), json.loads(json.dumps(IDEAS))
    bad["ideas"][1].update(cast=["Tahsin", "Imran"], places=["a café"])
    size, makeable, able = ideas.limits(s)
    assert "60 to 90 seconds" in size and "Tahsin, Ammu, Samira, Abbu, Mahmud" in makeable and "bedroom, office" in makeable
    problems = " ".join(ideas.check(bad, able))
    assert "'Imran' has no drawing" in problems and "'a café' has no picture" in problems
    assert ideas.check(IDEAS, able) == []


def test_painted_figure_picks_the_face_and_falls_back(tmp_path):
    Image.new("RGBA", (10, 20), (1, 2, 3, 255)).save(tmp_path / "neutral.png")
    Image.new("RGBA", (10, 1000), (9, 9, 9, 255)).save(tmp_path / "scared.png")
    f = paint.PaintedFigure(tmp_path, ["neutral", "scared"])
    assert f("scared").getpixel((0, 0))[0] == 9
    assert f("happy").getpixel((0, 0))[0] == 1
    assert f("scared", talk=1).height > 1000


IDEAS = {"ideas": [{"cast": ["Tahsin", "Abbu"], "places": ["bedroom"], "title": f"Idea {i}", "pitch": "Rafi hears the machines again and this time he follows the sound down into the basement.", "why": "the comment"} for i in range(4)]}


def test_ideas_use_the_story_so_far_and_the_comments():
    from autopilot.shows import ideas
    s = load("series/bangla-comedy")
    llm = FakeLLM({"ideas": IDEAS["ideas"][:2]}, IDEAS)
    prompts = []
    real = llm.complete
    llm.complete = lambda p: (prompts.append(p), real(p))[1]
    ctx = {"episodes": [{"title": "Water bill", "brief": "Abbu fights the landlord", "status": "approved",
                         "comments": [{"author": "owner", "text": "More Samira please"}]}],
           "ideas": [{"title": "Old idea", "status": "dismissed"}]}
    out = ideas.suggest(llm, s, ctx)
    assert len(out) == 4 and out[0]["title"] == "Idea 0"
    assert "More Samira please" in prompts[0] and "Old idea (dismissed)" in prompts[0] and "Water bill" in prompts[0]
    assert "Tahsin" in prompts[0]  # the bible went in
    assert llm.calls == 2  # the short answer was sent back
