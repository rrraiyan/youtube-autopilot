"""16 Dec owner feedback: pictures lagged behind the narration (one picture per sentence), charts appeared at random moments,
and generic pictures stayed. These cover phrase pictures, charts placed where they are spoken about, and judge scores."""
import json

from autopilot import timeline as tl
from autopilot.align import Word
from autopilot.judge import PictureJudge
from autopilot.models import Section
from autopilot.pipeline import _beat_time, _phrase_shots, _timed_slots


def test_a_long_sentence_is_cut_after_commas_and_before_joining_words():
    got = [t for _, t in tl.phrases("He works quickly under the warm Mediterranean sun, completely unaware that Mount Vesuvius "
                                    "is about to erupt and freeze his entire construction site in time for two thousand years.")]
    assert got[0] == "He works quickly under the warm Mediterranean sun,"
    assert all(tl.PHRASE_MIN <= len(t.split()) <= tl.PHRASE_MAX for t in got)
    assert " ".join(got).split() == ("He works quickly under the warm Mediterranean sun, completely unaware that Mount Vesuvius "
                                     "is about to erupt and freeze his entire construction site in time for two thousand years.").split()


def test_a_short_sentence_is_one_phrase_and_a_dash_is_a_cut_but_not_a_word():
    assert tl.phrases("The wall still stands today.") == [(0, "The wall still stands today.")]
    got = tl.phrases("The Romans mixed hot lime into the ash and sand — a method that let cracks heal on their own later.")
    assert len(got) == 2 and got[1][1].startswith("a method") and got[1][0] == 10  # the dash is not counted as a spoken word


def test_phrase_starts_use_the_word_times_and_shots_start_just_before_each_phrase():
    text = "Around the 2nd century BC, builders in Baiae began laying underwater foundations along the coast."
    words, _ = tl._spoken_words(text)
    s = tl.Spoken(0, text, 10.0, 16.0, [Word(w, 10.0 + 0.4 * i, 10.3 + 0.4 * i) for i, w in enumerate(words)])
    starts = tl.phrase_starts(s)
    assert [round(t, 2) for t, _ in starts] == [10.0, 12.0]  # "builders" is word 5
    plan = tl.plan_phrase_shots([s], 10.0, 16.25, 1.6)
    assert plan[0][0] == 10.0 and abs(plan[1][0] - (12.0 - tl.LEAD)) < 1 / tl.FPS and [k for *_, k in plan] == [0, 1]
    assert plan[-1][1] == tl.snap(16.25)


def test_a_phrase_said_too_fast_shares_the_shot_before_it():
    texts = ["Summer in the year 79 CE, at a bustling construction site in Pompeii, Italy."]
    words, _ = tl._spoken_words(texts[0])
    s = tl.Spoken(0, texts[0], 0.0, 4.0, [Word(w, 0.27 * i, 0.27 * i + 0.2) for i, w in enumerate(words)])
    plan = tl.plan_phrase_shots([s], 0.0, 4.25, 1.6)
    assert plan == [(0.0, tl.snap(4.25), 1)]  # the first phrase lasts 1.5 s: the section opens on the second phrase's picture


def test_phrase_shots_keep_the_directors_phrase_descriptions_else_repeat_the_sentences():
    section = Section("He works quickly under the warm Mediterranean sun, completely unaware that Mount Vesuvius is about to "
                      "erupt and freeze his site. The wall stands.", "q", [], shots=["mason at work", "standing wall"])
    texts, drafts = _phrase_shots(section)
    assert len(texts) == 4 and drafts == ["mason at work"] * 3 + ["standing wall"]
    section.shots = ["sunny Roman building site", "Mount Vesuvius volcano", "lava over a building site", "old Roman wall"]
    assert _phrase_shots(section)[1] == section.shots


def test_a_chart_starts_when_its_sentence_is_said_else_it_is_spread_evenly():
    lines = ["The Romans began building.", "The port of Caesarea was built with volcanic sand from Puteoli.", "It lasted."]
    spoken = [tl.Spoken(0, t, 4.0 * i, 4.0 * i + 3.5) for i, t in enumerate(lines)]
    beat = {"type": "map_route", "title": "Volcanic sand shipped to Caesarea", "points": [{"label": "Puteoli"}, {"label": "Caesarea"}]}
    assert _beat_time(beat, spoken) == 4.0
    assert _beat_time({"type": "counter", "value": 7, "title": "nothing shared"}, spoken) is None
    spans = [(0.0, 2.0), (2.0, 4.0), (3.9, 6.0), (6.0, 8.0), (8.0, 10.0), (10.0, 12.0)]
    pairs = _timed_slots(spans, [beat, {"type": "counter", "value": 1}], [4.0, None])
    assert [sl for sl, _ in pairs] == [2, 3] or [sl for sl, _ in pairs] == [2, 4]  # the map at its sentence; the counter evenly
    assert _timed_slots(spans, [beat], [0.0])[0][0] == 1  # never slot 0


class ScoreLLM:
    def __init__(self, scores):
        self.scores, self.prompts = scores, []

    def complete_images(self, prompt, jpegs):
        self.prompts.append(prompt)
        return json.dumps({"results": [{"picture": n + 1, "score": s, "reason": f"r{s}"} for n, s in enumerate(self.scores[:len(jpegs)])]})


def test_the_judge_reads_scores_and_old_fits_replies_and_keeps_reasons():
    judge = PictureJudge(ScoreLLM([5, 3, 1, 7]))
    items = [{"description": f"d{i}", "said": "s", "sentence": "the whole s", "jpeg": b"x"} for i in range(4)]
    assert judge.check("T", items) == [5, 3, 1, 5]
    assert items[1]["reason"] == "r3" and judge.stats["checked"] == 0  # counting is the caller's
    assert 'in the sentence "the whole s"' in judge.llm.prompts[0]
    old = PictureJudge(ScoreLLM([]))
    old.llm.complete_images = lambda p, j: json.dumps({"results": [{"picture": 1, "fits": False}, {"picture": 2, "fits": True}]})
    assert old.check("T", items[:2]) == [1, 4]


def test_the_judge_goes_on_after_a_failed_call_and_stops_after_three(capsys):
    class Flaky:
        calls = 0

        def complete_images(self, prompt, jpegs):
            self.calls += 1
            raise RuntimeError("503")

    judge = PictureJudge(Flaky(), batch=1)
    items = [{"description": "d", "said": "s", "jpeg": b"x"} for _ in range(5)]
    assert judge.check("T", items) == [None] * 5
    assert judge.llm.calls == 3 and judge.skipped
    out = capsys.readouterr().out
    assert out.count("a call failed") == 2 and "stopped (3 failed calls in a row)" in out
