import base64
import io
import json
import tomllib
from pathlib import Path

import pytest
from PIL import Image

from autopilot import story, story_images as si, usage
from autopilot.profile import load_profile
from autopilot.story_images import Expect
from fakes import FakeLLM

SERIES = tomllib.loads(Path("profiles/lighthouse-tales/series.toml").read_text(encoding="utf-8"))
NAMES = ["Elias", "Tom"]


def beat(text, chars=("Elias",), framing="medium", action="standing by a lamp"):
    return {"narration": text, "shot": {"characters": list(chars), "framing": framing, "action": action, "setting": "lamp room", "mood": "tense"}}


def episode(words_per_beat=14, n=10):
    beats = [beat("The lamp lit itself tonight.")] + [beat(" ".join(["word"] * words_per_beat) + ".") for _ in range(n - 2)]
    beats.append(beat("Who lit it? Comment A or B.", ()))
    return {"title": "The Lamp", "summary": "The lamp lit itself.", "twist_beat": 4, "beats": beats,
            "cliffhanger": {"question": "?", "choice_a": "Climb up", "choice_b": "Stay down"},
            "outlines": {"A": "He climbs.", "B": "He stays."}}


def test_valid_episode_passes():
    assert story.validate(episode(), NAMES) == []


@pytest.mark.parametrize("change,fragment", [
    (lambda e: e.update(beats=e["beats"][:3]), "beats"),
    (lambda e: e["beats"].__setitem__(0, beat("One two three four five six seven eight nine ten eleven twelve thirteen.")), "first line"),
    (lambda e: e["cliffhanger"].update(choice_b="climb up"), "two different choices"),
    (lambda e: e["beats"][2]["shot"].update(characters=["Ghost"]), "characters"),
    (lambda e: e.update(twist_beat=0), "twist_beat"),
    (lambda e: e["beats"][-1].update(narration="The end."), "comment"),
    (lambda e: e.update(outlines={"A": "x"}), "outlines"),
])
def test_validate_catches(change, fragment):
    e = episode()
    change(e)
    assert any(fragment in p for p in story.validate(e, NAMES))


def test_word_count_limits():
    assert any("words" in p for p in story.validate(episode(words_per_beat=3), NAMES))
    assert any("words" in p for p in story.validate(episode(words_per_beat=30), NAMES))


def test_writer_retries_with_problems_then_succeeds():
    bad = episode()
    bad["cliffhanger"]["choice_b"] = ""
    llm = FakeLLM([json.dumps(bad), json.dumps(episode())])
    ep = story.write_episode(llm, load_profile("lighthouse-tales"), SERIES)
    assert llm.calls == 2 and "two different choices" in llm.prompts[1]
    assert ep["number"] == 1 and ep["hook"] == "The lamp lit itself tonight."


def test_writer_gives_up():
    bad = json.dumps({"title": "x"})
    with pytest.raises(story.StoryError):
        story.write_episode(FakeLLM([bad] * 3), load_profile("lighthouse-tales"), SERIES)


def test_prompt_has_bible_previous_episodes_and_chosen_outline():
    series = story.log_episode(json.loads(json.dumps(SERIES)), {**episode(), "number": 1})
    p = story.writer_prompt(load_profile("lighthouse-tales"), series, chosen=(series["episodes"][0], "B"))
    assert "Elias" in p and "The lamp lit itself." in p and "He stays." in p
    assert "Write episode 2" in p


def test_bible_update_roundtrip():
    series = json.loads(json.dumps(SERIES))
    story.log_episode(series, {**episode(), "number": 1})
    story.log_episode(series, {**episode(), "number": 2, "title": "Two"}, (1, "A"))
    back = tomllib.loads(story.dump_series(series))
    assert back["characters"] == series["characters"] and back["setting"] == series["setting"]
    assert [e["number"] for e in back["episodes"]] == [1, 2] and back["episodes"][0]["chosen"] == "A"
    story.log_episode(back, {**episode(), "number": 2, "title": "Redo"})  # same number replaces
    assert [e["title"] for e in back["episodes"]] == ["The Lamp", "Redo"]


def test_shot_prompt_scale_count_hands_and_refs():
    chars = {c["name"]: c for c in SERIES["characters"]}
    one, names, exp = story.shot_prompt("STYLE", beat("x", ("Elias",), action="writing in a logbook")["shot"], chars)
    assert names == ["Elias"] and exp.count == 1 and "one full-size figure" in one and "Carved wooden hands" in one and "reference image 1" in one
    two, names, exp = story.shot_prompt("STYLE", beat("x", ("Elias", "Tom"), action="walking")["shot"], chars)
    assert exp.count == 2 and "both figures human-sized, standing on the floor" in two and "reference image 2" in two and "Carved wooden hands" not in two
    none, names, exp = story.shot_prompt("STYLE", beat("x", (), action="an open book")["shot"], chars)
    assert names == [] and exp.count == 0 and "no figures" in none
    assert "No text" in one and "navy" in one


def test_cache_key_depends_on_everything():
    k = si.cache_key("m", "p", ["a"], 1)
    assert k == si.cache_key("m", "p", ["a"], 1)
    assert len({k, si.cache_key("m2", "p", ["a"], 1), si.cache_key("m", "p2", ["a"], 1), si.cache_key("m", "p", ["b"], 1), si.cache_key("m", "p", ["a"], 2)}) == 5


def jpeg_b64():
    b = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(b, "JPEG")
    return base64.b64encode(b.getvalue()).decode()


class FakeResp:
    status_code = 200
    text = ""

    def json(self):
        return {"result": {"image": jpeg_b64()}}


class FakeHttp:
    def __init__(self):
        self.posts = []

    def post(self, url, **kw):
        self.posts.append(kw)
        return FakeResp()


def test_flux_caches_counts_and_limits(tmp_path):
    http = FakeHttp()
    gen = si.FluxClient("acct", "tok", tmp_path, limit=2, client=http)
    ref = tmp_path / "r.jpg"
    ref.write_bytes(b"ref")
    a = gen.generate("p", [ref], 1)
    assert gen.generate("p", [ref], 1) == a and gen.calls == 1 and gen.hits == 1
    assert "input_image_0" in http.posts[0]["files"] and http.posts[0]["files"]["seed"][1] == "1"
    gen.generate("p", [ref], 2)
    with pytest.raises(si.ImageBudget):
        gen.generate("p", [ref], 3)
    assert next(u for u in usage.today() if u["label"] == "Pictures")["used"] == 2


class FakeGen:
    def __init__(self, tmp):
        self.tmp, self.seeds = tmp, []

    def generate(self, prompt, refs, seed):
        self.seeds.append(seed)
        p = self.tmp / f"{seed}.jpg"
        p.write_bytes(b"x")
        return p


class FakeChecker:
    def __init__(self, by_seed_name):
        self.verdicts, self.calls = by_seed_name, 0

    def check(self, image, expect):
        self.calls += 1
        return self.verdicts[image.stem]


GOOD = {"figure_count": 1, "outfits_match": True, "scale_ok": True, "human_skin": False, "cartoon_face": False}


def test_failures_listing():
    e = Expect(1)
    assert si.failures(GOOD, e) == []
    assert si.failures({**GOOD, "figure_count": 2, "scale_ok": False, "human_skin": True}, e) == ["figure_count 2 != 1", "scale", "human_skin"]
    assert si.failures(None, e) == []


def test_pass_first_time_no_reroll(tmp_path):
    gen, chk = FakeGen(tmp_path), FakeChecker({"5": GOOD})
    r = si.make_checked(gen, chk, "p", [], Expect(1), 5)
    assert r.passed and not r.rerolled and gen.seeds == [5]


def test_fail_then_reroll_passes(tmp_path):
    gen, chk = FakeGen(tmp_path), FakeChecker({"5": {**GOOD, "scale_ok": False}, str(5 + si.REROLL_STEP): GOOD})
    r = si.make_checked(gen, chk, "p", [], Expect(1), 5)
    assert r.passed and r.rerolled and r.kept == "second" and r.seed == 5 + si.REROLL_STEP and len(r.attempts) == 2


def test_both_fail_keeps_better_and_logs(tmp_path):
    two = {**GOOD, "scale_ok": False, "cartoon_face": True}
    one = {**GOOD, "scale_ok": False}
    gen, chk = FakeGen(tmp_path), FakeChecker({"5": two, str(5 + si.REROLL_STEP): one})
    r = si.make_checked(gen, chk, "p", [], Expect(1), 5)
    assert not r.passed and r.kept == "second" and r.meta()["attempts"][1]["failures"] == ["scale"]
    gen2, chk2 = FakeGen(tmp_path), FakeChecker({"5": one, str(5 + si.REROLL_STEP): two})
    r2 = si.make_checked(gen2, chk2, "p", [], Expect(1), 5)
    assert not r2.passed and r2.kept == "first" and r2.rerolled


def test_unchecked_picture_is_not_rerolled(tmp_path):
    gen, chk = FakeGen(tmp_path), FakeChecker({"5": None})
    r = si.make_checked(gen, chk, "p", [], Expect(1), 5)
    assert gen.seeds == [5] and r.passed


def test_title_cards_added_to_ass():
    from autopilot.captions import karaoke_ass
    from autopilot.timeline import Spoken
    ass = story.add_title_cards(karaoke_ass([Spoken(0, "Hello there friend.", 0.0, 1.5)], 0.0, 10.0, vertical=True), "Hello there friend.", 3.0, 10.0)
    assert "Style: Hook" in ass and "Style: Cta" in ass and ",Hook,,0,0,0,,{\\fad(0,250)}Hello there friend." in ass
    assert "A or B?\\N" in ass and ass.index("Style: Hook") < ass.index("[Events]")


def test_an_episode_is_rendered_with_its_captions_hook_and_closing_question(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from autopilot.align import Word
    from autopilot.voice import Narration
    beats = [{"narration": "One line here.", "shot": {}}, {"narration": "Two lines here.", "shot": {}}]
    narr = Narration(paths=[[tmp_path / "a"], [tmp_path / "b"]], lengths=[[1.5], [1.5]],
                     words=[[[Word("One", 0.0, 0.4)]], [[Word("Two", 0.0, 0.4)]]])
    drawn = {}
    monkeypatch.setattr(story, "ensure_refs", lambda *a: ({}, {}))
    monkeypatch.setattr(story, "shot_prompt", lambda *a: ("p", [], None))
    monkeypatch.setattr(story, "make_checked", lambda *a: SimpleNamespace(path=tmp_path / "x.jpg", passed=True, rerolled=False, meta=dict, attempts=[]))
    monkeypatch.setattr(story, "narrate", lambda *a: narr)
    monkeypatch.setattr(story, "join_wavs", lambda *a: None)
    monkeypatch.setattr(story, "normalise", lambda *a: None)
    monkeypatch.setattr(story.motion, "parallax_clip", lambda *a, **k: None)
    monkeypatch.setattr(story, "contact_sheet", lambda *a: None)

    def render(audio, start, end, shots, overlays, ass, out, vertical):
        drawn.update(ass=ass, overlays=overlays, shots=len(shots), vertical=vertical)
        out.write_bytes(b"mp4")

    monkeypatch.setattr(story, "render_window", render)
    gen, checker = SimpleNamespace(calls=0, hits=0), SimpleNamespace(calls=0)
    ep = {"title": "T", "hook": "The lamp lit itself", "twist_beat": 1, "beats": beats}
    meta = story.render_episode(ep, {"characters": []}, SimpleNamespace(ai_style=""), gen, checker, None, tmp_path / "out", tmp_path, tmp_path)
    assert (tmp_path / "out" / "episode.mp4").exists() and drawn["shots"] == 2 and drawn["vertical"] and drawn["overlays"] == []
    assert "The lamp lit itself" in drawn["ass"] and "A or B?" in drawn["ass"] and "Style: Karaoke" in drawn["ass"]
    assert meta["seconds"] > 3
