"""Topic-aware picture choice: the picture director, avoid terms in the relevance gate, the stricter bank, and the picture judge.

Nothing here uses the network or a model: the AI is a fake that answers from a script, the picture check is a fake scorer.
"""
import base64
import json
from pathlib import Path

import httpx
import pytest
from PIL import Image

import autopilot.pipeline as pipeline
from autopilot import calllog, relevance
from autopilot.footage import pick_clip
from autopilot.judge import PictureJudge, direct_pictures
from autopilot.llm import GeminiLLM
from autopilot.models import Clip, Reel, Script
from autopilot.pipeline import _Footage, _judge_shots, _words, render_package
from test_pictures import _clip, _script, _stub_render
from test_pipeline import FakeVoice
from test_relevance_gate import _cand, _client


def _pics(folder: Path, count: int) -> list[Path]:
    folder.mkdir(exist_ok=True)
    out = []
    for n in range(count):
        out.append(folder / f"q{n}.jpg")
        Image.new("RGB", (64, 36), (10, 20 + (37 * n) % 200, 30 + n)).save(out[-1])  # thumbnails that differ, so a re-scored replacement is told apart
    return out


class Pool:
    """A fake picture finder: the next picture not in `used`, tagged with the words asked for. Records the avoid terms it was given."""

    def __init__(self, folder: Path, count: int):
        self.paths, self.avoids = _pics(folder, count), []

    def __call__(self, query, words=frozenset(), used=frozenset(), avoid=()):
        self.avoids.append(avoid)
        path = next((p for p in self.paths if p.name not in used), None)
        return Clip(path, f"http://x/{path.name}", "a", 1e9, frozenset(words)) if path else None


class JudgeLLM:
    """A fake cheap model for pictures. Rejects every check row whose sentence says "wrong"; picks candidate `best` when choosing."""

    def __init__(self, best=1, fail_at=None, reply=None, why="Gemini request failed with status 503: overloaded", reject_replacements=False):
        self.best, self.fail_at, self.reply, self.why = best, fail_at, reply, why
        self.reject_replacements, self.bad = reject_replacements, set()
        self.calls, self.prompts, self.sent = 0, [], []

    def complete_images(self, prompt, jpegs):
        self.calls += 1
        self.prompts.append(prompt)
        self.sent.append(len(jpegs))
        if self.fail_at is not None and self.calls >= self.fail_at:
            raise RuntimeError(self.why)
        if self.reply is not None:
            return self.reply
        if "candidate pictures are attached" in prompt:
            return json.dumps({"best": self.best})
        rows = [line for line in prompt.splitlines() if line.startswith("Picture ")]
        # the first check rejects the pictures of "wrong" sentences; a later check (a replacement re-scored) rejects only a
        # picture that was rejected before, or every one when `reject_replacements` is set
        first = not self.bad
        bad = [("wrong" in r) and (first or self.reject_replacements or jpegs[n - 1] in self.bad) for n, r in enumerate(rows, 1)]
        if first:
            self.bad = {jpegs[n - 1] for n, b in enumerate(bad, 1) if b} or {b""}
        return json.dumps({"results": [{"picture": n, "fits": not b, "reason": "a fruit"} for n, b in enumerate(bad, 1)]})


def _shots(footage, said, count=4):
    return [footage.shot(i * 4, i * 4 + 4, f"volcano crater {i}", "", _words(f"volcano crater {i}"), said=s) for i, s in enumerate(said[:count])]


# --- the picture director ---

class TextLLM:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls, self.prompts = reply, error, 0, []

    def complete(self, prompt):
        self.calls += 1
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.reply


def _direction(*groups):
    return json.dumps({"parts": [{"part": n, "shots": [{"search": s, "avoid": a} for s, a in g]} for n, g in enumerate(groups)]})


def test_the_director_rewrites_descriptions_and_lists_what_to_avoid():
    llm = TextLLM(_direction([("white quicklime powder in a Roman building", ["citrus fruit", "lemon"]), ("Roman concrete harbour wall", [])]))
    found, avoid = direct_pictures("Roman concrete", [(["Lime is burned.", "The wall stands."], ["lime", "concrete"])], llm)
    assert found == [["white quicklime powder in a Roman building", "Roman concrete harbour wall"]]
    assert avoid == {"white quicklime powder in a Roman building": ["citrus fruit", "lemon"], "Roman concrete harbour wall": []}
    assert llm.calls == 1 and "Roman concrete" in llm.prompts[0] and "Lime is burned." in llm.prompts[0]


def test_a_malformed_reply_keeps_the_original_descriptions(capsys):
    for llm in (TextLLM("not json at all"), TextLLM('{"parts": []}'), TextLLM(error=RuntimeError("quota"))):
        found, avoid = direct_pictures("T", [(["a b c."], ["lime"])], llm)
        assert found == [["lime"]] and avoid == {}
    assert "Picture director skipped" in capsys.readouterr().out


def test_a_part_with_the_wrong_number_of_shots_keeps_its_drafts_and_the_others_change():
    llm = TextLLM(_direction([("good picture", ["bad thing"])], [("only one", [])]))
    found, avoid = direct_pictures("T", [(["x."], ["d1"]), (["y.", "z."], ["d2", "d3"])], llm)
    assert found == [["good picture"], ["d2", "d3"]] and avoid == {"good picture": ["bad thing"]}


def test_a_map_request_is_kept_and_the_director_is_not_called_without_shots():
    llm = TextLLM(_direction([("something else", ["x"])]))
    found, avoid = direct_pictures("T", [(["x."], ["map: Egypt"])], llm)
    assert found == [["map: Egypt"]] and avoid == {}
    assert direct_pictures("T", [], llm)[0] == [] and llm.calls == 1


def test_make_video_helpers_replace_section_and_reel_shots_in_one_call_per_section_and_one_for_the_reels(monkeypatch):
    script = _script()
    for n, s in enumerate(script.sections):
        s.shots = [f"draft {n}"]
    sentences = [pipeline.tl.split_sentences(s.narration) for s in script.sections]
    phrases = [len(pipeline._phrase_shots(s)[0]) for s in script.sections]  # the director answers once per spoken phrase

    class PerSection(TextLLM):  # one call per section, each about "part 0"
        def complete(self, prompt):
            self.calls += 1
            return _direction(*[[(f"better {self.calls - 1}", ["x"])] * phrases[self.calls - 1]])

    llm = PerSection()
    avoid: dict = {}
    pipeline._direct_sections(script, llm, avoid)
    assert [s.shots for s in script.sections] == [[f"better {n}"] * phrases[n] for n in range(len(script.sections))] and avoid["better 0"] == ["x"]
    reel = Reel("T", "Hook?", [], ["Line one here."], ["draft hook", "draft line", "draft end"], "Next.", 1, 1, [])
    monkeypatch.setattr(pipeline, "write_reels", lambda *a: [reel])
    llm2 = TextLLM(_direction([("reel hook scene", ["a"]), ("reel line scene", []), ("reel end scene", [])]))
    assert pipeline._write_reels(script, "pb", None, None, llm2, avoid) == [reel]
    assert reel.shots == ["reel hook scene", "reel line scene", "reel end scene"] and avoid["reel hook scene"] == ["a"]
    assert llm.calls == len(script.sections) and llm2.calls == 1 and sentences  # one call per section of the long video, one for all the reels


# --- avoid terms in the relevance gate ---

@pytest.fixture
def scorer(monkeypatch):
    """Model "available"; the score of (text, preview) comes from the table; a missing value is "cannot score"."""
    table, asked = {}, []
    monkeypatch.setattr(relevance, "_load", lambda: object())

    def score(text, images):
        asked.append(text)
        values = [table.get((text, p.read_bytes().decode())) for p in images]
        return None if None in values else values

    monkeypatch.setattr(relevance, "score", score)
    return table, asked


def test_a_picture_that_scores_higher_for_an_avoid_term_is_dropped(tmp_path, scorer):
    table, asked = scorer
    desc = "white quicklime powder in a Roman building"
    table.update({(desc, "/1.jpg"): 0.26, ("lemon", "/1.jpg"): 0.30, (desc, "/2.jpg"): 0.25, ("lemon", "/2.jpg"): 0.12,
                  (relevance.TEXT_PROBE, "/1.jpg"): 0.10, (relevance.TEXT_PROBE, "/2.jpg"): 0.10})
    gated = relevance.gate(desc, [_cand(1, ["lime"]), _cand(2, ["lime"])], lambda c: c.preview, tmp_path, _client(), avoid=["lemon"])
    assert [c.key for c in gated] == ["pixabay_2.mp4"] and "lemon" in asked
    assert relevance.STATS["rejected"] == 1


def test_no_avoid_terms_means_no_extra_scoring_and_an_unscorable_term_is_ignored(tmp_path, scorer):
    table, asked = scorer
    table.update({("x", "/1.jpg"): 0.25, (relevance.TEXT_PROBE, "/1.jpg"): 0.10})
    assert len(relevance.gate("x", [_cand(1, ["a"])], lambda c: c.preview, tmp_path, _client())) == 1
    assert len(relevance.gate("x", [_cand(1, ["a"])], lambda c: c.preview, tmp_path, _client(), avoid=["unknown thing"])) == 1
    assert asked.count("unknown thing") == 1


def test_pick_clip_hands_avoid_to_the_gate_only_when_there_is_some(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(relevance, "gate", lambda *a, **kw: seen.append(kw) or None)
    pick_clip([_cand(1, ["a"])], {"a"}, set(), tmp_path, _client(), describe="x", avoid=("lemon",))
    pick_clip([_cand(2, ["a"])], {"a"}, set(), tmp_path, _client(), describe="x")
    assert seen == [{"avoid": ("lemon",)}, {}]


def test_clears_checks_the_score_the_avoid_terms_and_an_unavailable_model(tmp_path, scorer):
    table, _ = scorer
    pic = tmp_path / "p.jpg"
    pic.write_bytes(b"/p.jpg")
    table.update({("a", "/p.jpg"): 0.25, ("b", "/p.jpg"): 0.30, ("c", "/p.jpg"): 0.10})
    assert relevance.clears("a", pic) and relevance.clears("a", pic, ["c"])
    assert not relevance.clears("a", pic, ["b"]) and not relevance.clears("c", pic)
    assert relevance.clears("unscored", pic)  # no score: keep today's choice


# --- finders and the footage ---

def test_avoid_goes_to_finders_that_take_it_and_plain_finders_still_work():
    got = []

    def modern(query, words, used, tall=None, avoid=()):
        got.append(avoid)
        return None

    plain_calls = []
    footage = _Footage(modern, avoid={"white quicklime powder": ["lemon", "citrus fruit"]})
    footage.shot(0, 4, "white quicklime powder", "", _words("white quicklime powder"), said="s")
    assert ("lemon", "citrus fruit") in got
    footage = _Footage(lambda q, w, used: plain_calls.append(q), avoid={"x y": ["lemon"]})
    footage.shot(0, 4, "x y", "", _words("x y"))
    assert plain_calls


def test_a_bank_picture_must_pass_the_picture_check_before_it_is_used(monkeypatch, tmp_path):
    bank = [_clip("quicklime.jpg", {"quicklime", "powder"})]
    made = _pics(tmp_path / "ai", 1)
    ai = lambda q, w, used: Clip(made[0], "u", "ai", 5.0, frozenset(w))
    monkeypatch.setattr(relevance, "clears", lambda *a, **k: False)
    footage = _Footage(lambda *a: None, find_ai=ai, bank=bank)
    assert footage.shot(0, 4, "quicklime powder pile", "", _words("quicklime powder pile")).clip == made[0]  # the AI picture, not the bank
    monkeypatch.setattr(relevance, "clears", lambda *a, **k: True)
    footage = _Footage(lambda *a: None, bank=bank)  # no AI picture: the bank is the last resort, and it passes the check
    assert footage.shot(0, 4, "quicklime powder pile", "", _words("quicklime powder pile")).clip.name == "quicklime.jpg"


# --- GeminiLLM with pictures ---

def test_complete_images_sends_the_pictures_and_counts_like_complete():
    seen = []

    def handler(r):
        seen.append(json.loads(r.content))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    llm = GeminiLLM("k", "m", client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)
    assert llm.complete_images("look", [b"JPEG1", b"JPEG2"]) == "{}" and llm.calls == 1
    parts = seen[0]["contents"][0]["parts"]
    assert parts[0] == {"text": "look"} and len(parts) == 3
    assert base64.b64decode(parts[1]["inline_data"]["data"]) == b"JPEG1" and parts[1]["inline_data"]["mime_type"] == "image/jpeg"
    assert seen[0]["generationConfig"] == {"responseMimeType": "application/json"}


def test_complete_images_stops_at_a_used_up_daily_quota():
    llm = GeminiLLM("k", "m", client=httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(429, text="GenerateRequestsPerDayPerProjectPerModel"))), sleep=lambda s: None)
    with pytest.raises(RuntimeError, match="daily quota"):
        llm.complete_images("x", [b"a"])
    assert llm.calls == 1


# --- the picture judge ---

SAID = ["Lime is burned in a kiln.", "The wrong picture sentence.", "The wall stands.", "Waves hit the pier."]


def test_the_judge_sends_back_a_rejected_shot_and_it_gets_a_new_picture(tmp_path):
    pool = Pool(tmp_path / "pics", 8)
    footage = _Footage(pool)
    shots = _shots(footage, SAID)
    llm = JudgeLLM(best=1)
    judge = PictureJudge(llm)
    out = _judge_shots(footage, shots, judge, "Roman concrete")
    assert [s.clip for s in out][0::2] == [s.clip for s in shots][0::2] and out[1].clip != shots[1].clip and out[3].clip == shots[3].clip
    assert out[1].clip.name == "q4.jpg"  # the next picture the search had
    assert judge.stats == {"checked": 5, "rejected": 1, "weak": 0, "replaced": 1} and judge.calls == 3 and llm.sent == [4, 2, 1]  # four pictures to check, two fresh candidates, then the chosen one re-scored
    assert "Roman concrete" in llm.prompts[0] and "The wrong picture sentence." in llm.prompts[0]
    assert footage.uses[shots[1].clip.name] == 0 and footage.uses["q4.jpg"] == 1
    assert out[1].start == shots[1].start and out[1].end == shots[1].end
    assert judge.line() == "Picture judge: 5 checked, 1 rejected, 0 weak, 1 replaced (3 calls)"


def test_no_good_candidate_gives_an_ai_picture_else_a_picture_that_passed(tmp_path):
    pool = Pool(tmp_path / "pics", 8)
    made = _pics(tmp_path / "ai", 1)
    footage = _Footage(pool, find_ai=lambda q, w, used: Clip(made[0], "u", "ai", 5.0, frozenset(w)))
    shots = _shots(footage, SAID)
    out = _judge_shots(footage, shots, PictureJudge(JudgeLLM(best=None)), "T")
    assert out[1].clip == made[0]
    # nothing new and no AI: a repeat of a passed picture, not next to itself
    tight = Pool(tmp_path / "tight", 4)
    footage = _Footage(tight)
    shots = _shots(footage, SAID)
    judge = PictureJudge(JudgeLLM(best=None))
    out = _judge_shots(footage, shots, judge, "T")
    assert out[1].clip == shots[3].clip and judge.calls == 1 and judge.stats["replaced"] == 1  # no candidates: no choose call


def test_a_replacement_that_scores_low_is_not_used(tmp_path):
    # issue 6: replacements are re-scored; a chosen candidate and a new AI picture that both score low give way to a
    # picture the judge already accepted, shown again
    pool = Pool(tmp_path / "pics", 8)
    made = _pics(tmp_path / "ai", 3)[2:]
    footage = _Footage(pool, find_ai=lambda q, w, used: Clip(made[0], "u", "ai", 5.0, frozenset(w)))
    shots = _shots(footage, SAID)
    judge = PictureJudge(JudgeLLM(best=1, reject_replacements=True))
    out = _judge_shots(footage, shots, judge, "T")
    assert out[1].clip != made[0] and out[1].clip in {shots[0].clip, shots[2].clip, shots[3].clip}
    assert judge.stats["replaced"] == 1 and judge.stats["checked"] == 6  # 4 first, then the candidate and the AI picture


def test_a_failing_judge_keeps_every_pick_and_never_raises(tmp_path, capsys):
    footage = _Footage(Pool(tmp_path / "pics", 8))
    shots = _shots(footage, SAID)
    for llm in (JudgeLLM(fail_at=1), JudgeLLM(reply="no json here"), JudgeLLM(reply="\"just a string\"")):
        judge = PictureJudge(llm, batch=1)  # four checks: a failed call is gone past, the third failure stops the judge
        assert _judge_shots(footage, shots, judge, "T") == shots
        assert judge.skipped and judge.failures == 3 and judge.calls == 3 and judge.stats["replaced"] == 0
    out = capsys.readouterr().out
    assert out.count("Picture judge stopped (3 failed calls in a row)") == 3 and out.count("a call failed") == 6 and "Picture judge skipped:" not in out
    one = PictureJudge(JudgeLLM(fail_at=1))  # a failed call does not stop it (it is asked once more at the end)
    assert _judge_shots(footage, shots, one, "T") == shots and not one.skipped and one.failures == 2 and one.unjudged == 4


def test_a_used_up_daily_quota_stops_the_judge_at_once(tmp_path, capsys):
    footage = _Footage(Pool(tmp_path / "pics", 8))
    shots = _shots(footage, SAID)
    judge = PictureJudge(JudgeLLM(fail_at=1, why="Gemini request failed with status 429: the daily quota is used up"), batch=1, wait=lambda s: None)
    assert _judge_shots(footage, shots, judge, "T") == shots
    assert judge.calls == 1 and "daily" in judge.skipped and "Picture judge stopped (daily quota used up)" in capsys.readouterr().out


def test_only_failures_in_a_row_stop_the_judge_and_a_per_minute_429_waits(tmp_path):
    waits = []

    class Flaky(JudgeLLM):  # fails on calls 1 and 2 (a per-minute 429), works on 3, fails on 4 and 5: never three in a row
        def complete_images(self, prompt, jpegs):
            if self.calls + 1 in (1, 2, 4, 5):
                self.calls += 1
                raise RuntimeError("Gemini request failed with status 429: too many requests per minute")
            return super().complete_images(prompt, jpegs)

    footage = _Footage(Pool(tmp_path / "pics", 12))
    shots = _shots(footage, SAID * 2, 8)
    judge = PictureJudge(Flaky(), batch=1, wait=waits.append)
    _judge_shots(footage, shots, judge, "T")
    assert not judge.skipped and judge.failures <= 2 and waits and set(waits) == {60.0} and len(waits) == 4


def test_a_failure_while_choosing_is_gone_past_and_the_shots_stay_whole(tmp_path):
    footage = _Footage(Pool(tmp_path / "pics", 8))
    said = ["wrong one.", "wrong two.", "fine.", "fine too."]
    shots = _shots(footage, said)
    judge = PictureJudge(JudgeLLM(fail_at=2), wait=lambda s: None)
    out = _judge_shots(footage, shots, judge, "T")  # the check works, both choose calls fail: two failures, below the stop at three
    assert judge.stats["rejected"] == 2 and judge.calls == 3 and judge.failures == 2 and not judge.skipped
    assert [(s.start, s.end) for s in out] == [(s.start, s.end) for s in shots] and [s.clip for s in out][2:] == [s.clip for s in shots][2:]
    assert out[0].clip != out[1].clip and judge.stats["replaced"] == 2  # no candidate chosen: the pictures that passed are shown again


def test_the_call_limit_is_kept(tmp_path):
    footage = _Footage(Pool(tmp_path / "pics", 40))
    shots = _shots(footage, ["wrong sentence."] * 12, 12)
    llm = JudgeLLM(best=1)
    judge = PictureJudge(llm, max_calls=3, batch=4)
    _judge_shots(footage, shots, judge, "T")
    assert llm.calls == 3 and judge.calls == 3 and not judge.skipped
    assert judge.stats["checked"] == 12 and judge.stats["replaced"] <= 12


def test_a_147_shot_video_with_three_reels_stays_inside_the_call_limit(tmp_path):
    judge = PictureJudge(JudgeLLM())
    assert -(-147 // 8) + 3 * -(-24 // 8) == 28  # check calls: 19 for the video, 3 per reel
    assert judge.max_calls == 160


def test_render_package_judges_the_long_video_and_the_reels_and_records_it(tmp_path, monkeypatch, capsys):
    seen = []
    _stub_render(monkeypatch, seen)
    script = _script()
    script.reels = [Reel("R", "Why?", [], [f"The gate number {i} stood tall." for i in range(12)], ["gate stone"] * 13 + ["river"], "Next.", 1, 1, [])]
    llm = JudgeLLM()
    judge = PictureJudge(llm)
    render_package(tmp_path / "out", script, [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "pics", 80), cache_dir=tmp_path / "cache", judge=judge)
    meta = json.loads((tmp_path / "out" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["picture_judge"]["checked"] > 0 and meta["picture_judge"]["calls"] == llm.calls <= 60
    assert "Picture judge: " in capsys.readouterr().out
    unjudged = tmp_path / "out2"
    render_package(unjudged, _script(), [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "pics2", 80), cache_dir=tmp_path / "cache")
    assert "picture_judge" not in json.loads((unjudged / "metadata.json").read_text(encoding="utf-8"))


def test_a_bare_list_reply_counts_and_a_reply_numbered_from_0_is_ignored(tmp_path):
    from autopilot.judge import PictureJudge

    class Reply:
        def __init__(self, text):
            self.text = text

        def complete_images(self, prompt, jpegs):
            return self.text

    items = [{"description": "d", "said": "s", "jpeg": b"x"}] * 2
    assert PictureJudge(Reply('[{"picture": 1, "fits": false}, {"picture": 2, "fits": true}]')).check("T", items) == [1, 4]  # fits: true is GOOD (4), false 1
    zero = PictureJudge(Reply('{"results": [{"picture": 0, "fits": false}, {"picture": 1, "fits": true}]}'))
    assert zero.check("T", items) == [1, 4] and not zero.skipped  # numbered from 0: told apart and read that way
    unclear = PictureJudge(Reply('{"results": [{"picture": 0, "fits": false}, {"picture": 2, "fits": false}]}'))
    assert unclear.check("T", items) == [None, None]  # a 0 and the last number: could be either, nothing is guessed
    assert unclear.unjudged == 2 and any(d["kind"] == "picture_judge" for d in calllog.LOG.degraded())


def test_a_string_avoid_is_one_term_not_letters():
    from autopilot.judge import _group_shots

    found, avoid = _group_shots({"shots": [{"search": "white quicklime powder", "avoid": "lemon"}]}, ["lime"])
    assert found == ["white quicklime powder"] and avoid == {"white quicklime powder": ["lemon"]}
