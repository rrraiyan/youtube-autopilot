import json
import wave
from pathlib import Path

import pytest

from autopilot.shows.show import load
from autopilot.sitcom import animate, shorts
from autopilot.sitcom.run import Runner


def lines(seconds=10.0, n=12, split=6):
    out = []
    for i in range(n):
        ln = animate.Line(i, "a", 0 if i < split else 1, "neutral", "down", "wide", f"line {i}")
        ln.start, ln.end = i * seconds, i * seconds + seconds - 0.3
        out.append(ln)
    return out


def pick(a, b, **over):
    return {"from_line": a, "to_line": b, "headline": "Sold out", "title": "T", "description": "d", "tags": ["x"], "why": "w"} | over


EP = {"title": "E", "description": "d", "tags": ["x"]}


@pytest.mark.parametrize("bad,word", [([pick(0, 0)], "lasts"), ([pick(0, 5)], "lasts"), ([pick(4, 7)], "two scenes"), ([pick(0, 2), pick(2, 4)], "shares"),
                                      ([pick(0, 99)], "real lines"), ([pick(0, True)], "real lines"), ([pick(0, 2, tags=["#a"])], "tags"),
                                      ([pick(0, 2, headline="one two three four five six seven eight")], "headline")])
def test_check_catches_bad_picks(bad, word):
    assert any(word in p for p in shorts.check({"episode": EP, "shorts": bad}, lines(), 1, 5))


def test_check_accepts_good_picks_and_count_follows_length():
    assert shorts.check({"episode": EP, "shorts": [pick(0, 2), pick(3, 5), pick(6, 9)]}, lines(), 3, 5) == []
    assert shorts.how_many(176) == (3, 5) and shorts.how_many(60) == (1, 2) and shorts.how_many(75) == (1, 3) and shorts.how_many(20) == (1, 1)


def test_timing_matches_the_real_audio(tmp_path):
    wavs = []
    for i, s in enumerate((1.0, 0.5, 2.0)):
        with wave.open(str(tmp_path / f"{i}.wav"), "wb") as f:
            f.setnchannels(1), f.setsampwidth(2), f.setframerate(24000)
            f.writeframes(b"\1\1" * int(24000 * s))
        wavs.append(tmp_path / f"{i}.wav")
    a, b = lines(n=3), lines(n=3)
    for x in (a, b):
        x[1].pause = 1.5
    animate.join_voices(a, wavs, tmp_path / "all.wav")
    shorts.timed(b, wavs)
    assert [t for x in a for t in (x.start, x.end)] == pytest.approx([t for x in b for t in (x.start, x.end)])
    assert a[2].start == pytest.approx(1.5 + 2 * animate.GAP + 1.5)


class LLM:
    calls = 0

    def complete(self, prompt):
        self.calls += 1
        return json.dumps({"episode": EP, "shorts": [pick(0, 2), pick(3, 5), pick(6, 9)]})


def test_choice_is_asked_once_per_recording(tmp_path):
    llm, show = LLM(), load("series/bangla-comedy")
    shorts.choose(llm, show, lines(), tmp_path)
    shorts.choose(llm, show, lines(), tmp_path)
    assert llm.calls == 1
    shorts.choose(llm, show, lines(9.0), tmp_path)
    assert llm.calls == 2


class Dash:
    on = True

    def __init__(self):
        self.said = []

    def report(self, run_id, **k):
        self.said.append(k)


def test_a_run_finishes_even_when_its_shorts_fail(tmp_path, monkeypatch):
    ep = tmp_path / "e.json"
    ep.write_text('{"title": "T"}', encoding="utf-8")
    dash = Dash()
    r = Runner(ep, tmp_path / "out", [], sleep=lambda s: None, dashboard=dash)
    for step in ("prepare_step", "voices_step", "paint_step"):
        monkeypatch.setattr(r, step, lambda: True)
    ran = []
    monkeypatch.setattr(r, "run", lambda args: (ran.append(args[0]), (1 if "shorts" in args[0] else 0, ""))[1])
    assert r.main() == 0 and Path(tmp_path / "out" / "DONE").exists()
    assert ran.count("autopilot.sitcom.shorts") == 2
    assert dash.said[-1]["status"] == "awaiting_approval" and "could not be finished" in dash.said[-1]["detail"]


def test_headline_is_a_caption_in_a_bangla_font_with_its_style():
    from autopilot import captions
    ass = captions.with_headline(captions.karaoke_ass([], 0, 5, vertical=True), "আম্মু ঢুকলে?", 3.5)
    assert ass.index("Style: Headline") < ass.index("[Events]") < ass.index("আম্মু ঢুকলে?")
    assert ass.count("[Events]") == 1 and "0:00:03.50,Headline" in ass
