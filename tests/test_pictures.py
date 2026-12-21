"""Lane C: the topic picture bank, hold and repeat caps, crops, data scenes in the shot loop, archive video, fallback issue.

Nothing here uses the network or renders a video: searches are fakes or recorded-shape answers, and the render step is a spy.
"""
import json
import time
from pathlib import Path

import httpx
import pytest
from PIL import Image

import autopilot.pipeline as pipeline
from autopilot import archives, relevance, scenes
from autopilot.footage import Candidate, pick_clip
from autopilot.models import Clip, Reel, Script
from autopilot.package import write_package
from autopilot.pipeline import (
    HOLD_LONG, HOLD_REEL, MAX_FALLBACKS, _another_crop, _Footage, _words, bank_queries, beat_slots, build_bank, cap_spans,
    render_package,
)
from test_pipeline import FakeVoice, script_json

WIDE = (1920, 1080)
TALL = (1080, 1920)


def _clip(name, tags=(), seconds=1e9):
    return Clip(Path(name), f"page/{name}", "someone", seconds, frozenset(tags))


def _pictures(folder: Path, count: int) -> list[Path]:
    folder.mkdir(exist_ok=True)
    paths = []
    for n in range(count):
        paths.append(folder / f"p{n}.jpg")
        Image.new("RGB", (64, 36), (10, 20, 30 + n)).save(paths[-1])
    return paths


class Pool:
    """A fake picture finder with `count` pictures: the next one not in `used`, tagged with the words it was asked for."""

    def __init__(self, folder: Path, count: int):
        self.paths, self.calls = _pictures(folder, count), []

    def __call__(self, query, words=frozenset(), used=frozenset()):
        self.calls.append(query)
        path = next((p for p in self.paths if p.name not in used), None)
        return Clip(path, f"http://x/{path.name}", "a", 1e9, frozenset(words)) if path else None


# --- 1. the topic picture bank ---

def test_bank_queries_are_six_to_ten_and_broad():
    plain = Script.from_dict(json.loads(script_json()))
    queries = bank_queries("Roman concrete", plain)
    assert queries[0] == "Roman concrete" and 6 <= len(queries) <= 10 and len(set(map(str.lower, queries))) == len(queries)
    many = Script.from_dict(json.loads(script_json()))
    for n, section in enumerate(many.sections):
        section.visual_query, section.heading = f"scene {n}", f"heading {n}"
    assert len(bank_queries("T", many)) == 10  # never more than ten
    assert 6 <= len(bank_queries("T", None)) <= 10  # a topic alone is padded with general angles


def test_bank_takes_round_by_round_and_stops_at_sixty(tmp_path):
    pool = Pool(tmp_path / "pics", 90)
    bank = build_bank("Black holes", None, pool)
    assert len(bank) == 60 and len({c.path for c in bank}) == 60
    assert len(set(pool.calls)) >= 6  # several searches each contributed


def test_bank_keeps_what_there_is_when_the_sources_run_dry(tmp_path):
    bank = build_bank("Black holes", None, Pool(tmp_path / "pics", 12))
    assert len(bank) == 12
    assert build_bank("Black holes", None, None) == []  # no picture sources: no bank


def test_a_rerender_reads_the_saved_bank_and_searches_nothing(tmp_path):
    cache = tmp_path / "cache"
    first = build_bank("Black holes", None, Pool(tmp_path / "pics", 20), cache)
    pool = Pool(tmp_path / "pics", 20)
    again = build_bank("Black holes", None, pool, cache)
    assert pool.calls == [] and [c.path for c in again] == [c.path for c in first] and again[0].tags == first[0].tags
    # a week later (or with a picture gone) it searches again
    (first[0].path).unlink()
    build_bank("Black holes", None, pool, cache)
    assert pool.calls


def test_another_set_of_picture_sources_does_not_reuse_a_bank(tmp_path):
    cache = tmp_path / "cache"
    pool = Pool(tmp_path / "pics", 20)
    pool.sources = ("commons", "openverse")
    build_bank("Black holes", None, pool, cache)
    same = Pool(tmp_path / "pics", 20)
    same.sources = ("commons", "openverse")
    build_bank("Black holes", None, same, cache)
    assert same.calls == []  # same sources: the saved bank
    other = Pool(tmp_path / "pics", 20)
    other.sources = ("nasa", "commons", "openverse")
    build_bank("Black holes", None, other, cache)
    assert other.calls  # another profile's sources: searched again
    assert len(list(cache.glob("bank_*.json"))) == 2


def test_a_failing_search_does_not_lose_the_bank(tmp_path):
    pool = Pool(tmp_path / "pics", 5)

    def flaky(query, words, used):
        if query == "Black holes":
            raise RuntimeError("down")
        return pool(query, words, used)

    assert len(build_bank("Black holes", None, flaky)) == 5


def test_fallback_pictures_come_from_the_bank_not_from_earlier_shots():
    bank = [_clip("bank1.jpg", {"galaxy"}), _clip("bank2.jpg", {"star"})]
    footage = _Footage(lambda *a: None, lambda q, w, used: _clip("first.jpg", w) if "first.jpg" not in used else None, bank=bank)
    footage.shot(0, 4, "ship lock", "", _words("ship lock"))  # first.jpg
    shot = footage.shot(4, 8, "volcano crater", "", _words("volcano crater"))  # nothing found
    assert shot.clip.name in {"bank1.jpg", "bank2.jpg"} and footage.fallbacks["any_earlier"] == 1
    assert [c.path.name for c in footage.clips] == ["first.jpg", shot.clip.name]  # credited once it is shown


def test_an_ai_picture_of_the_phrase_beats_a_bank_picture_that_matches():
    bank = [_clip("dome.jpg", {"pantheon", "rome", "dome"})]
    ai = []
    footage = _Footage(lambda *a: None, None, None, lambda q, w, used: ai.append(q) or _clip("ai.png", w), bank=bank)
    shot = footage.shot(0, 4, "Pantheon Rome dome", "", _words("Pantheon Rome dome"), named=True)
    assert shot.clip.name == "ai.png" and ai == ["pantheon rome dome"]  # the AI comes before the bank
    no_ai = _Footage(lambda *a: None, None, None, lambda q, w, used: None, bank=bank)
    assert no_ai.shot(0, 4, "Pantheon Rome dome", "", _words("Pantheon Rome dome"), named=True).clip.name == "dome.jpg"  # the bank is next


# --- 2. hold and repeat caps ---

def test_cap_spans_splits_long_spans_only():
    assert cap_spans([(0.0, 4.0), (4.0, 12.0)], HOLD_LONG) == [(0.0, 4.0), (4.0, 8.0), (8.0, 12.0)]
    out = cap_spans([(0.0, 3.4), (3.4, 9.0)], HOLD_REEL)
    assert all(b - a <= HOLD_REEL for a, b in out) and out[0][0] == 0.0 and out[-1][1] == 9.0
    assert all(out[i][1] == out[i + 1][0] for i in range(len(out) - 1))  # still tiles without gaps


def test_a_picture_is_used_at_most_twice_and_never_back_to_back():
    footage = _Footage(lambda *a: None, bank=[_clip("a.jpg"), _clip("b.jpg")])
    seen = [footage.shot(i * 4, i * 4 + 4, "volcano", "", _words("volcano")).clip for i in range(6)]
    names = [c.name if c else None for c in seen]
    assert names[:4] in (["a.jpg", "b.jpg", "a.jpg", "b.jpg"], ["b.jpg", "a.jpg", "b.jpg", "a.jpg"]) and names[4:] == [None, None]
    assert footage.uses == {"a.jpg": 2, "b.jpg": 2}


def test_the_same_picture_never_runs_on_when_nothing_new_fits():
    footage = _Footage(lambda q, w, used: _clip("v.mp4", w, 30.0) if "v.mp4" not in used else None)
    assert footage.shot(0, 4, "Gatun Lake", "", {"gatun", "lake"}, named=True).clip.name == "v.mp4"
    assert footage.shot(4, 8, "Gatun Lake", "", {"gatun", "lake"}, named=True).clip is None  # a card, not v.mp4 held on


def test_a_repeat_gets_another_crop_than_the_first_showing():
    footage = _Footage(lambda *a: None, bank=[_clip("a.jpg"), _clip("b.jpg")], vertical=True)
    shots = [footage.shot(i * 4, i * 4 + 4, "volcano", "", _words("volcano")) for i in range(4)]
    first, second = {s.clip.name: s.crop for s in shots[:2]}, {s.clip.name: s.crop for s in shots[2:]}
    assert all(first[n] != second[n] and second[n] is not None for n in first)
    long = _Footage(lambda *a: None, bank=[_clip("a.jpg"), _clip("b.jpg")])  # the long video never crops, repeats included
    assert all(long.shot(i * 4, i * 4 + 4, "volcano", "", _words("volcano")).crop is None for i in range(4))


def test_another_crop_overlaps_least_with_the_first():
    assert _another_crop(None, False) != (0.0, 0.0, 1.0, 1.0)
    assert _another_crop((0.0, 0.0, 0.8, 0.8), False) == (0.2, 0.2, 0.8, 0.8)
    assert _another_crop((0.0, 0.0, 0.5, 1.0), True) == (0.5, 0.0, 0.5, 1.0)


def _stub_render(monkeypatch, seen):
    def spy(narration, a, b, shots, overlays, srt, out, vertical=False, **kw):
        seen.append((vertical, shots))
        out.write_bytes(b"")

    monkeypatch.setattr(pipeline, "render_window", spy)
    monkeypatch.setattr(pipeline, "concat", lambda parts, out, audio=None: out.write_bytes(b""))
    monkeypatch.setattr(pipeline, "check_media", lambda path: [])


def _script():
    return Script.from_dict(json.loads(script_json()))


def _reel(beats=(), n=1):
    lines = [f"The stone gate number {i} stood tall above the quiet river." for i in range(12)]
    return Reel(f"Gate {n}", "Why did nobody guard the gate?", [], lines, ["Stone gate"] * 13 + ["old river"], f"Part {n + 1} shows who did it.", n, 1, list(beats))


def test_a_whole_video_respects_hold_and_repeat_caps(tmp_path, monkeypatch):
    seen = []
    _stub_render(monkeypatch, seen)
    pool = Pool(tmp_path / "pics", 25)  # fewer pictures than shots: the rest come back from the bank
    script = _script()
    script.reels = [_reel(n=1), _reel(n=2)]
    issues = render_package(tmp_path / "out", script, [], FakeVoice(), lambda *a: None, find_image=pool, cache_dir=tmp_path / "cache")
    for vertical, cap in ((False, HOLD_LONG), (True, HOLD_REEL)):
        shots = [s for v, ss in seen if v == vertical for s in ss]
        assert shots and all(s.end - s.start <= cap + 0.05 for s in shots), (vertical, max(s.end - s.start for s in shots))
    long_shots = [s for v, ss in seen if not v for s in ss]
    runs = [long_shots] + [ss for v, ss in seen if v]  # the long video as one run, each reel on its own
    for run in runs:
        assert all(a.clip != b.clip for a, b in zip(run, run[1:]) if a.clip), "the same picture twice in a row"
    assert all(s.crop is None for s in long_shots if s.kind == "photo")  # the long video never crops
    by_clip = {}
    for s in long_shots:
        if s.clip:
            by_clip.setdefault(s.clip, []).append(s.crop)
    assert max(len(v) for v in by_clip.values()) == 2
    reel_clips = {}
    for v, ss in seen:
        for s in ss if v else []:
            if s.clip and s.kind == "photo":
                reel_clips.setdefault((id(ss), s.clip), []).append(s.crop)
    assert all(first != again and again is not None for c in reel_clips.values() if len(c) == 2 for first, again in [c])  # a reel repeat has a crop of its own
    assert any("fell back" in i.detail for i in issues)  # 25 pictures cannot cover ~55 shots


def test_phrases_sharing_one_map_stay_one_shot(tmp_path, monkeypatch):
    seen = []
    _stub_render(monkeypatch, seen)
    script = _script()
    script.sections[1].shots = ["map: Egypt"]  # every phrase of the section is described by the same map
    maps = []

    def find_map(q, w, used, **kw):
        maps.append(q)
        return _clip(f"egypt{len(maps)}.png", {"egypt"})

    render_package(tmp_path / "out", script, [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "pics", 60), find_map=find_map, cache_dir=tmp_path / "cache")
    shots = [s for v, ss in seen if not v for s in ss]
    assert maps and all(a.clip != b.clip for a, b in zip(shots, shots[1:]) if a.clip), "a map followed itself"
    phrases = len(pipeline._phrase_shots(script.sections[1])[0])
    assert len(maps) < phrases  # neighbouring phrases with the same map were merged, not one map shot per phrase


# --- 3. crop ---

def test_focus_picks_the_window_the_picture_check_prefers(tmp_path, monkeypatch):
    path = tmp_path / "wide.jpg"
    Image.new("RGB", (400, 200), (90, 90, 90)).save(path)
    monkeypatch.setattr(relevance, "score", lambda text, images: [0.20, 0.21, 0.25, 0.22])  # whole, left, middle, right
    assert relevance.focus("a dome", path) == (0.1, 0.0, 0.8, 1.0)
    monkeypatch.setattr(relevance, "score", lambda text, images: [0.25, 0.21, 0.255, 0.22])  # nothing clearly better than the whole
    assert relevance.focus("a dome", path) is None
    monkeypatch.setattr(relevance, "score", lambda text, images: None)  # no model
    assert relevance.focus("a dome", path) is None
    monkeypatch.setattr(relevance, "score", lambda text, images: [0.2, 0.3, 0.2, 0.2])
    assert relevance.focus("a dome", path, vertical=True) == (0.0, 0.0, 0.5, 1.0)  # a tall frame takes a narrower window
    assert relevance.focus("a dome", tmp_path / "missing.jpg") is None


def test_shot_crop_comes_from_the_picture_check_else_the_centre(monkeypatch):
    boxes = iter([(0.1, 0.0, 0.8, 1.0), None])
    monkeypatch.setattr(relevance, "focus", lambda text, path, vertical=False: next(boxes))
    footage = _Footage(lambda *a: None, lambda q, w, used: _clip(f"{len(used)}.jpg", w) if len(used) < 2 else None, vertical=True)
    first = footage.shot(0, 4, "calm sea", "", _words("calm sea"))
    second = footage.shot(4, 8, "calm sea", "", _words("calm sea"))
    assert first.crop == (0.1, 0.0, 0.8, 1.0) and second.crop is None  # None is the render's centre
    assert first.kind == "photo"
    long = _Footage(lambda *a: None, lambda q, w, used: _clip("long.jpg", w))  # the long video's photos get no crop at all
    assert long.shot(0, 4, "calm sea", "", _words("calm sea")).crop is None


def test_a_video_shot_has_no_crop_and_a_map_is_never_cropped():
    footage = _Footage(lambda q, w, used: _clip("v.mp4", w, 30.0), None, lambda q, w, used: _clip("egypt.png", {"egypt"}))
    assert footage.shot(0, 4, "calm sea", "", _words("calm sea")).crop is None
    assert footage.shot(4, 8, "map: Egypt", "", {"egypt"}).crop is None


# --- 4. data scenes in the shot loop ---

def _beat(**kw):
    return {"type": "counter", "title": "Years", "value": "2000", "unit": "years", "source": "a book", **kw}


def _fake_render(calls, give_back=False):
    def render(beat, background, size, out):
        calls.append((beat, background, size, out))
        if give_back and background is not None:
            return background
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"mp4")
        return out

    return render


def test_beats_are_spread_over_a_section():
    assert beat_slots(10, 2) == [3, 6] and beat_slots(0, 2) == [] and beat_slots(4, 1) == [2]
    # slot 0 holds the heading or hook text: never a beat there; with no slot after it the beat is dropped
    assert beat_slots(1, 1) == [] and beat_slots(3, 3) == [1, 2] and all(0 not in beat_slots(n, m) for n in range(6) for m in range(1, 5))


def _footage_with_bank(tmp_path, n=6):
    return _Footage(lambda *a: None, bank=[Clip(p, "u", "a", 1e9, frozenset({"years"})) for p in _pictures(tmp_path / "bank", n)])


def test_a_beat_takes_the_slot_it_covers_and_is_a_data_shot(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(scenes, "render", _fake_render(calls))
    footage = _footage_with_bank(tmp_path)
    spans = [(i * 4.0, i * 4.0 + 4.0) for i in range(6)]
    shots = pipeline.shots_for(footage, spans, [_beat()], WIDE, tmp_path / "scenes", "s0",
                               lambda x, y: footage.shot(x, y, "volcano", "", _words("volcano")), HOLD_LONG)
    data = [s for s in shots if s.kind == "data"]
    assert len(data) == 1 and data[0].clip == tmp_path / "scenes" / "s0_beat0.mp4"
    # the counter lasts 4 s: it takes exactly the slot it starts at (the fourth of six), the others stay pictures
    assert (data[0].start, data[0].end) == (12.0, 16.0) and len(shots) == 6
    beat, background, size, out = calls[0]
    assert size == WIDE and background in {c.path for c in footage.bank}
    assert all(a.end == b.start for a, b in zip(shots, shots[1:]))  # no gap, no overlap
    assert shots[4].clip != background and [c.path for c in footage.clips].count(background) == 1  # credited, and not shown again right after


def test_a_long_scene_takes_several_slots(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(scenes, "render", _fake_render(calls))
    footage = _footage_with_bank(tmp_path)
    beat = {"type": "timeline", "events": [{"label": "a"}, {"label": "b"}, {"label": "c"}], "source": "s"}  # 4.7 s
    assert scenes.duration(beat) == pytest.approx(4.7)
    spans = [(i * 3.0, i * 3.0 + 3.0) for i in range(8)]
    shots = pipeline.shots_for(footage, spans, [beat], WIDE, tmp_path / "scenes", "s0",
                               lambda x, y: footage.shot(x, y, "volcano", "", _words("volcano")), HOLD_LONG)
    data = [s for s in shots if s.kind == "data"]
    # the scene ends near its own length (4.7 s), not at the 6 s span end: the rest of that span is a normal picture shot
    assert len(data) == 1 and data[0].start == 12.0 and data[0].end == pytest.approx(16.7, abs=0.05)
    after = shots[shots.index(data[0]) + 1]
    assert after.kind != "data" and after.start == data[0].end and after.end == 18.0 and shots[-1].end == 24.0
    assert all(a.end == b.start for a, b in zip(shots, shots[1:]))


def test_a_scene_takes_the_nearest_span_end_without_a_split_when_close(tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, "render", _fake_render([]))
    footage = _footage_with_bank(tmp_path)
    spans = [(i * 4.0, i * 4.0 + 4.0) for i in range(4)]  # a 5 s scene (compare_bars, 4 bars: 4.8 s) ends at 4 s: nearest, 0.8 s short
    beat = {"type": "compare_bars", "bars": [{"label": str(n), "value": n + 1} for n in range(4)], "source": "s"}
    n = len(pipeline.shots_for(footage, spans, [beat], WIDE, tmp_path / "scenes", "s0", lambda x, y: footage.shot(x, y, "volcano", "", _words("volcano")), HOLD_LONG))
    assert n == 4


def test_an_unusable_beat_leaves_a_normal_shot(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(scenes, "render", _fake_render(calls, give_back=True))  # scenes.render hands the picture back
    footage = _footage_with_bank(tmp_path)
    spans = [(i * 4.0, i * 4.0 + 4.0) for i in range(4)]
    shots = pipeline.shots_for(footage, spans, [_beat(value="n/a")], WIDE, tmp_path / "scenes", "s0",
                               lambda x, y: footage.shot(x, y, "volcano", "", _words("volcano")), HOLD_LONG)
    assert len(shots) == 4 and all(s.kind != "data" for s in shots) and calls
    # and a scene that raises, or a section too short to show it, does not fail the video either
    monkeypatch.setattr(scenes, "render", lambda *a: (_ for _ in ()).throw(RuntimeError("ffmpeg")))
    footage = _footage_with_bank(tmp_path)
    assert all(s.kind != "data" for s in pipeline.shots_for(
        footage, spans, [_beat()], WIDE, tmp_path / "scenes", "s1", lambda x, y: footage.shot(x, y, "volcano", "", _words("volcano")), HOLD_LONG))
    monkeypatch.setattr(scenes, "render", _fake_render(calls))
    short = [(0.0, 1.0)]
    assert [s.kind for s in pipeline.shots_for(footage, short, [_beat()], WIDE, tmp_path / "scenes", "s2",
                                               lambda x, y: footage.shot(x, y, "volcano", "", _words("volcano")), HOLD_LONG)] != ["data"]


def test_section_and_reel_beats_reach_the_render_at_their_own_size(tmp_path, monkeypatch):
    seen, calls = [], []
    _stub_render(monkeypatch, seen)
    monkeypatch.setattr(scenes, "render", _fake_render(calls))
    script = _script()
    script.sections[2].beats = [_beat()]
    script.reels = [_reel([_beat(value="300", unit="metres")])]
    pool = Pool(tmp_path / "pics", 60)
    issues = render_package(tmp_path / "out", script, [], FakeVoice(), lambda *a: None, find_image=pool, cache_dir=tmp_path / "cache")
    assert sorted(c[2] for c in calls) == [TALL, WIDE]
    kinds = {v: [s.kind for v2, ss in seen if v2 == v for s in ss] for v in (False, True)}
    assert kinds[False].count("data") == 1 and kinds[True].count("data") == 1
    assert not any("fell back" in i.detail for i in issues)  # 60 pictures: nothing repeated


def test_sections_without_beats_are_unchanged(tmp_path, monkeypatch):
    seen, calls = [], []
    _stub_render(monkeypatch, seen)
    monkeypatch.setattr(scenes, "render", _fake_render(calls))
    render_package(tmp_path / "out", _script(), [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "pics", 60))
    assert calls == [] and all(s.kind != "data" for _, ss in seen for s in ss)


# --- 5. archive video ---

IA_SEARCH = {"response": {"docs": [
    {"identifier": "roman-aqueduct", "title": "Roman aqueduct film", "creator": "Ann Archive", "licenseurl": "https://creativecommons.org/publicdomain/mark/1.0/"},
    {"identifier": "nc-film", "title": "Roman forum NC", "licenseurl": "http://creativecommons.org/licenses/by-nc/4.0/"},
    {"identifier": "big-film", "title": "Roman huge film", "licenseurl": "http://creativecommons.org/licenses/by-sa/3.0/"},
    {"identifier": "no-licence", "title": "Roman something"},
]}}


def _ia_meta(name, size, length="42.5"):
    return {"metadata": {"subject": "rome;aqueduct", "description": "<b>Water</b> channels of Rome"},
            "files": [{"name": name, "format": "h.264", "size": str(size), "length": length}, {"name": "x.ogv", "format": "Ogg Video", "size": "5"}]}


def _ia_handler(seen):
    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/advancedsearch.php":
            return httpx.Response(200, json=IA_SEARCH)
        if "roman-aqueduct" in request.url.path and "metadata" in request.url.path:
            return httpx.Response(200, json=_ia_meta("roman-aqueduct_512kb.mp4", 12_000_000))
        if "big-film" in request.url.path and "metadata" in request.url.path:
            return httpx.Response(200, json=_ia_meta("big-film.mp4", 400_000_000))
        if request.url.host == "archive.org" and "/download/" in request.url.path:
            return httpx.Response(200, content=b"video")
        return httpx.Response(404)

    return handler


def test_archive_licences_allow_commercial_use_only():
    ok = {
        "https://creativecommons.org/publicdomain/mark/1.0/": "Public domain", "http://creativecommons.org/publicdomain/zero/1.0/": "CC0",
        "http://creativecommons.org/licenses/by/4.0/": "CC BY 4.0", "https://creativecommons.org/licenses/by-sa/3.0": "CC BY-SA 3.0",
        "http://creativecommons.org/licenses/publicdomain/": "Public domain",
    }
    ok.update({
        "https://creativecommons.org/licenses/by/3.0/us/": "CC BY 3.0", "http://creativecommons.org/licenses/by-sa/4.0/deed.en": "CC BY-SA 4.0",
        "https://creativecommons.org/licenses/by/4.0/legalcode": "CC BY 4.0", "https://creativecommons.org/licenses/by-sa/2.0/uk/legalcode": "CC BY-SA 2.0",
        "http://creativecommons.org/licenses/by/3.0/de/deed.de": "CC BY 3.0",
    })
    for url, name in ok.items():
        assert archives.archive_licence(url) == name
    for url in ("http://creativecommons.org/licenses/by-nc/4.0/", "https://creativecommons.org/licenses/by-nd/2.0/",
                "https://creativecommons.org/licenses/by-nc-sa/3.0/", "http://example.com/licence", "", None,
                "https://creativecommons.org/licenses/by-nc/3.0/us/", "https://creativecommons.org/licenses/by-nd/4.0/deed.en",
                "https://creativecommons.org/licenses/by-nc-nd/4.0/legalcode", "https://creativecommons.org/licenses/by-nc-sa/4.0/deed.en"):
        assert archives.archive_licence(url) is None


def test_internet_archive_video_keeps_licensed_small_mp4s_with_a_credit(tmp_path):
    seen = []
    found = archives.internet_archive_video_search("Roman aqueduct", tmp_path, httpx.Client(transport=httpx.MockTransport(_ia_handler(seen))))
    assert [c.key.startswith("archive_") for c in found] == [True]  # NC refused, the 400 MB file refused, no licence refused
    c = found[0]
    assert c.author == "Ann Archive (Public domain, Internet Archive)" and c.page_url == "https://archive.org/details/roman-aqueduct"
    assert c.url == "https://archive.org/download/roman-aqueduct/roman-aqueduct_512kb.mp4" and c.seconds == 42.5
    assert {"roman", "aqueduct", "water"} <= c.tags
    assert "licenseurl" in seen[0] and not any("nc-film" in s for s in seen)  # the licence is asked for in the search itself
    again = len(seen)
    archives.internet_archive_video_search("Roman aqueduct", tmp_path, httpx.Client(transport=httpx.MockTransport(_ia_handler(seen))))
    assert len(seen) == again  # cached


def test_internet_archive_clock_lengths_are_read_and_a_bad_one_skips_only_its_item(tmp_path):
    lengths = {"roman-aqueduct": "01:02:03", "big-film": "oops"}
    docs = [IA_SEARCH["response"]["docs"][0], {**IA_SEARCH["response"]["docs"][2], "identifier": "odd-film"},
            {**IA_SEARCH["response"]["docs"][0], "identifier": "short-film"}]
    lengths.update({"odd-film": "not a time", "short-film": "02:03"})

    def handler(request):
        if request.url.path == "/advancedsearch.php":
            return httpx.Response(200, json={"response": {"docs": docs}})
        ident = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json=_ia_meta(f"{ident}.mp4", 1_000_000, lengths[ident]))

    found = archives.internet_archive_video_search("roman film", tmp_path, httpx.Client(transport=httpx.MockTransport(handler)))
    assert [c.seconds for c in found] == [3723.0, 123.0]  # H:M:S and M:S; the unreadable item alone is skipped
    assert [archives._seconds(v) for v in ("42.5", "7", "1:30", None)] == [42.5, 7.0, 90.0, 0.0]


def test_internet_archive_errors_give_nothing(tmp_path):
    assert archives.internet_archive_video_search("x", tmp_path, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))) == []
    assert archives.internet_archive_video_search("  ", tmp_path, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))) == []


def _commons_page(n, title, licence, short, mime="video/webm", duration=30.0, size=9_000_000, derivatives=None):
    return {
        "pageid": n, "title": f"File:{title}.webm", "index": n,
        "videoinfo": [{
            "thumburl": f"https://upload.wikimedia.org/thumb/{title}.webm/320px--{title}.webm.jpg",
            "url": f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{title}.webm", "size": size, "width": 3840, "height": 2160,
            "duration": duration, "mime": mime,
            "derivatives": derivatives if derivatives is not None else [
                {"src": f"https://upload.wikimedia.org/t/{title}.480p.webm", "width": 854, "bandwidth": 400000},
                {"src": f"https://upload.wikimedia.org/t/{title}.720p.webm", "width": 1280, "bandwidth": -1},
            ],
            "extmetadata": {
                "License": {"value": licence}, "LicenseShortName": {"value": short},
                "Artist": {"value": '<a href="//commons.wikimedia.org/wiki/User:Q">Quahadi</a>'},
                "ImageDescription": {"value": "Flight over the Colosseum"}, "ObjectName": {"value": title},
            },
        }],
    }


def test_commons_video_licences_and_credit(tmp_path):
    pages = {str(n): p for n, p in enumerate([
        _commons_page(1, "Colosseum flight", "cc-by-sa-4.0", "CC BY-SA 4.0"),
        _commons_page(2, "Forum walk", "cc-by-nc-4.0", "CC BY-NC 4.0"),
        _commons_page(3, "Arch of Titus", "pd", "Public domain"),
        _commons_page(4, "Huge original", "cc0", "CC0", size=900_000_000, derivatives=[]),
        _commons_page(5, "Audio only", "cc0", "CC0", mime="audio/ogg"),
    ], 1)}
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(200, json={"query": {"pages": pages}})

    found = archives.commons_video_search("colosseum", tmp_path, httpx.Client(transport=httpx.MockTransport(handler)))
    assert [c.page_url for c in found] == ["https://commons.wikimedia.org/?curid=1", "https://commons.wikimedia.org/?curid=3"]
    first = found[0]
    assert first.author == "Quahadi (CC BY-SA 4.0, Wikimedia Commons)" and first.seconds == 30.0
    assert first.url.endswith("Colosseum flight.480p.webm")  # the 720p copy reports no size (-1), the original is 4K: the 480p copy it is
    assert {"colosseum", "flight"} <= first.tags
    assert first.preview == "https://upload.wikimedia.org/thumb/Colosseum flight.webm/320px--Colosseum flight.webm.jpg"  # the picture check can judge it
    assert "viurlwidth=320" in str(seen[0])
    assert "filetype%3Avideo" in str(seen[0]) and "derivatives" in str(seen[0])
    archives.commons_video_search("colosseum", tmp_path, httpx.Client(transport=httpx.MockTransport(handler)))
    assert len(seen) == 1  # cached


def test_archive_video_finder_picks_a_clip_credited_like_the_others(tmp_path):
    seen = []
    client = httpx.Client(transport=httpx.MockTransport(_ia_handler(seen)))
    find = archives.archive_video_finder(tmp_path, client)
    clip = find("Roman aqueduct", {"roman", "aqueduct"}, set())
    assert clip is not None and clip.path.read_bytes() == b"video" and clip.seconds == 42.5 and "aqueduct" in clip.tags
    assert find("Roman aqueduct", {"roman", "aqueduct"}, {clip.path.name}) is None  # not used twice
    out = tmp_path / "pkg"
    write_package(out, Script("t", "T", "Desc", [], "TH", [], []), [], [clip], [])
    description = json.loads((out / "metadata.json").read_text(encoding="utf-8"))["description"]
    assert "Ann Archive (Public domain, Internet Archive) - https://archive.org/details/roman-aqueduct" in description


def test_archive_video_finder_counts_only_clips_the_video_kept(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(_ia_handler([])))
    find = archives.archive_video_finder(tmp_path, client, clips=1)
    first = find("Roman aqueduct", {"roman", "aqueduct"}, set())
    assert first is not None
    # the first clip was rejected by the shot (not in used): it does not use up the cap
    assert find("Roman aqueduct", {"roman", "aqueduct"}, set()) is not None
    # once the video keeps it (it is in used), the cap of one is reached
    assert find("Roman aqueduct", {"roman", "aqueduct"}, {first.path.name}) is None


def test_archive_video_finder_limits_searches_and_clips(tmp_path):
    seen = []
    client = httpx.Client(transport=httpx.MockTransport(_ia_handler(seen)))
    find = archives.archive_video_finder(tmp_path, client, searches=2)
    for q in ("zzz one", "zzz two", "zzz three"):
        find(q, {"zzz"}, set())
    searches = [s for s in seen if "advancedsearch" in s]
    assert len(searches) == 2  # the third query is never sent
    taken = archives.archive_video_finder(tmp_path, client, clips=0)
    assert taken("Roman aqueduct", {"roman", "aqueduct"}, set()) is None


def test_wikimedia_downloads_send_the_contact_agent(tmp_path):
    agents = []

    def handler(request):
        agents.append(request.headers["user-agent"])
        return httpx.Response(200, content=b"video")

    cand = Candidate("commons_video_x.webm", {"rome"}, 20.0, "https://upload.wikimedia.org/t/x.webm", "p", "a")
    assert pick_clip([cand], {"rome"}, set(), tmp_path, httpx.Client(transport=httpx.MockTransport(handler)), min_overlap=1) is not None
    assert agents and "autopilot" in agents[0]


def test_stock_search_is_tried_before_archive_video(tmp_path, monkeypatch):
    from autopilot import __main__ as cli

    monkeypatch.setattr(cli, "pexels_candidates", lambda *a: [])
    asked = []
    monkeypatch.setattr(archives, "archive_video_finder", lambda cache, client: lambda q, w, u, tall=None: asked.append(q) or "archive clip")
    find = cli.choose_finder({"PEXELS_API_KEY": "k"}, tmp_path, httpx.Client())
    assert find("roman aqueduct", {"roman"}, set()) == "archive clip" and asked == ["roman aqueduct"]


# --- 6. fallbacks are counted and reported ---

def test_data_shots_become_pictures_in_the_shorts_cut_from_the_long_video():
    pic = lambda n, a, b, **kw: pipeline.Shot(a, b, Path(n), **{"kind": "photo", **kw})
    shots = [pic("a.jpg", 0, 4), pipeline.Shot(4, 8, Path("chart.mp4"), kind="data"), pic("b.jpg", 8, 12), pipeline.Shot(12, 16, Path("c2.mp4"), kind="data")]
    out = pipeline._without_data(shots)
    assert [s.clip.name for s in out] == ["a.jpg", "a.jpg", "b.jpg", "b.jpg"] and all(s.kind == "photo" for s in out)
    assert [(s.start, s.end) for s in out] == [(0, 4), (4, 8), (8, 12), (12, 16)]
    alone = pipeline._without_data([pipeline.Shot(0, 4, Path("chart.mp4"), kind="data")])
    assert alone[0].clip is None


def test_shorts_fallback_never_uses_the_landscape_chart(tmp_path, monkeypatch):
    seen, calls = [], []
    _stub_render(monkeypatch, seen)
    monkeypatch.setattr(scenes, "render", _fake_render(calls))
    script = _script()
    script.sections[2].beats = [_beat()]
    render_package(tmp_path / "out", script, [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "pics", 60), cache_dir=tmp_path / "cache")
    assert any(s.kind == "data" for v, ss in seen if not v for s in ss)
    assert all(s.kind != "data" for v, ss in seen if v for s in ss) and any(v for v, _ in seen)


def test_plain_cards_issue_says_no_fitting_picture_was_left(tmp_path, monkeypatch):
    _stub_render(monkeypatch, [])
    issues = render_package(tmp_path / "out", _script(), [], FakeVoice(), lambda *a: None)
    assert any("plain cards: no fitting picture was left" in i.detail and "no picture at all" not in i.detail for i in issues)


def test_more_than_five_fallbacks_is_an_issue_and_five_is_not(tmp_path, monkeypatch):
    seen = []
    _stub_render(monkeypatch, seen)
    issues = render_package(tmp_path / "a", _script(), [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "pics", 60))
    assert not any("fell back" in i.detail for i in issues)
    meta = json.loads((tmp_path / "a" / "metadata.json").read_text(encoding="utf-8"))["picture_fallbacks"]
    assert meta["reused"] + meta["any_earlier"] == 0
    issues = render_package(tmp_path / "b", _script(), [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "pics2", 20))
    meta = json.loads((tmp_path / "b" / "metadata.json").read_text(encoding="utf-8"))["picture_fallbacks"]
    n = meta["reused"] + meta["any_earlier"]
    assert n > MAX_FALLBACKS
    assert any(i.check == "media" and i.detail.startswith(f"{n} shots fell back") for i in issues)


def test_an_ai_picture_with_text_in_it_is_not_used_and_a_clean_one_is(monkeypatch):
    monkeypatch.setattr(relevance, "shows_text", lambda text, path: path.name == "texty.jpg")
    for name, expect in (("texty.jpg", None), ("clean.jpg", "clean.jpg")):
        footage = _Footage(lambda *a: None, None, None, lambda q, w, used, n=name: _clip(n, w), bank=[])
        shot = footage.shot(0, 4, "stone aqueduct arches", "", _words("stone aqueduct arches"), ai_ok=True)
        assert (shot.clip.name if shot.clip else None) == expect


def test_shows_text_scores_the_file_itself(tmp_path, monkeypatch):
    from PIL import Image
    from autopilot import relevance
    picture = tmp_path / "p.jpg"
    Image.new("RGB", (32, 32), (10, 120, 200)).save(picture)
    seen = []
    monkeypatch.setattr(relevance, "score", lambda text, images: seen.extend(images) or [0.3] * len(images))
    relevance.shows_text("a dome", picture)
    assert seen and all(isinstance(i, (str, bytes)) or hasattr(i, "read_bytes") for i in seen)  # paths or bytes, never an opened picture


def test_backup_searches_follow_the_channel_and_go_back_to_neutral():
    from autopilot import judge, pipeline
    try:
        pipeline.configure_channel(["NASA photo", "telescope image"], "- real telescope photos")
        qs = bank_queries("Black hole", None)
        assert "Black hole NASA photo" in qs and not any("museum" in q or "ruins" in q for q in qs)
        assert "real telescope photos" in judge.DIRECTOR_PROMPT.format(topic="t", channel=judge._channel_rules(), parts="[]")
        assert "real telescope photos" in judge.CHECK_PROMPT.format(topic="t", channel=judge._channel_rules(), rows="")
    finally:
        pipeline.configure_channel(None, "")
    assert not any("museum" in q or "history" in q for q in bank_queries("Black hole", None))
    assert judge._channel_rules() == ""
