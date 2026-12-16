import json
from pathlib import Path

import pytest

from autopilot.models import Clip, Script
from autopilot.pipeline import _Footage, _keywords, _words


def _clip(name, tags, seconds=20.0):
    return Clip(Path(name), f"page/{name}", "someone", seconds, frozenset(tags))


class Finder:
    """Returns the first unused clip whose tags share a word with what is said, like the real finder."""

    def __init__(self, library):
        self.library, self.queries = library, []

    def __call__(self, query, words, used):
        self.queries.append(query)
        for clip in self.library.get(query, []):
            if clip.path.name not in used and clip.tags & words:
                return clip
        return None


def test_words_drop_filler_and_plurals():
    assert _words("The ships and their locks") == {"ship", "lock"}


def test_keywords_pick_longest_content_words():
    assert _keywords("Engineers built the Gatun Dam across the Chagres River.") == "Chagres Gatun River"


def test_each_shot_searches_its_own_description():
    finder = Finder({
        "ship in lock": [_clip("a.mp4", {"ship", "lock"})],
        "jungle river": [_clip("b.mp4", {"jungle", "river"})],
    })
    footage = _Footage(finder)
    first = footage.shot(0, 5, "ship in lock", "canal", _words("ship in lock"))
    second = footage.shot(5, 10, "jungle river", "canal", _words("jungle river"))
    assert (first.clip.name, second.clip.name) == ("a.mp4", "b.mp4")
    assert finder.queries == ["ship in lock", "jungle river"]


def test_unrelated_clip_never_used_card_instead():
    finder = Finder({"ship in lock": [_clip("city.mp4", {"city", "night"})], "canal": []})
    shot = _Footage(finder).shot(0, 5, "ship in lock", "canal", _words("ship in lock"))
    assert shot.clip is None


def test_good_match_reuses_unshown_part_without_new_download():
    finder = Finder({"ship in lock": [_clip("a.mp4", {"ship", "lock"}, seconds=30)], "jungle": [_clip("j.mp4", {"jungle"})]})
    footage = _Footage(finder)
    footage.shot(0, 5, "ship in lock", "canal", _words("ship lock"))
    footage.shot(5, 10, "jungle", "canal", _words("jungle"))
    third = footage.shot(10, 15, "ship in lock again", "canal", _words("ship lock"))
    assert third.clip.name == "a.mp4" and third.offset == 5  # continues where it stopped: no part twice
    assert finder.queries == ["ship in lock", "jungle"]


def test_section_query_is_the_fallback_but_must_still_match():
    finder = Finder({"rare thing": [], "canal": [_clip("c.mp4", {"canal", "boat"})]})
    shot = _Footage(finder).shot(0, 5, "rare thing", "canal", _words("canal boat rare"))
    assert shot.clip.name == "c.mp4"


def test_script_shots_are_optional_and_checked():
    base = {
        "topic": "t", "title": "t", "description": "d", "tags": [], "thumbnail_text": "x", "shorts": [0],
        "sections": [{"narration": "n", "visual_query": "q", "claims": []}],
    }
    assert Script.from_dict(base).sections[0].shots == []
    base["sections"][0]["shots"] = ["ship in lock"]
    assert Script.from_dict(base).sections[0].shots == ["ship in lock"]
    base["sections"][0]["shots"] = [1]
    with pytest.raises(ValueError):
        Script.from_dict(base)


def test_one_common_word_is_not_a_match():
    # seen in a real run: "aerial view of desert expanse" showed the Amazon; "river branching out" any river
    finder = Finder({
        "aerial view of desert expanse": [_clip("amazon.mp4", {"aerial", "view", "amazon", "forest"})],
        "river branching out": [_clip("creek.mp4", {"river", "forest", "stream"})],
        "red desert sand dunes": [_clip("dunes.mp4", {"desert", "dune", "sand"})],
    })
    footage = _Footage(finder)
    assert footage.shot(0, 5, "aerial view of desert expanse", "", _words("aerial view of desert expanse")).clip is None
    assert footage.shot(5, 10, "river branching out", "", _words("river branching out")).clip is None
    assert footage.shot(10, 15, "red desert sand dunes", "", _words("red desert sand dunes")).clip.name == "dunes.mp4"


def test_named_shot_needs_every_name():
    london = _clip("london.mp4", {"river", "night", "london", "thames"})
    geese = _clip("geese.jpg", {"nile", "goose", "bird"})
    nile = _clip("nile.jpg", {"nile", "river", "night", "cairo"})
    footage = _Footage(Finder({}), Finder({"Nile River at night": [london, nile], "Blue Nile water": [geese]}))
    assert footage.shot(0, 5, "Blue Nile water", "", _words("Blue Nile water"), named=True).clip is None
    assert footage.shot(5, 10, "Nile River at night", "", _words("Nile River at night"), named=True).clip is None  # Finder gives London first
    footage = _Footage(Finder({}), Finder({"Nile River at night": [nile]}))
    assert footage.shot(0, 5, "Nile River at night", "", _words("Nile River at night"), named=True).clip.name == "nile.jpg"


def test_named_place_in_description_rejects_same_name_elsewhere():
    # "Pantheon" alone also matched a London theatre; naming the city in the description keeps that picture out
    london = _clip("theatre.jpg", {"pantheon", "theatre", "london"})
    rome = _clip("dome.jpg", {"pantheon", "rome", "dome"})
    only_london = _Footage(Finder({}), Finder({"Pantheon Rome dome": [london]}))
    assert only_london.shot(0, 5, "Pantheon Rome dome", "", _words("Pantheon Rome dome"), named=True).clip is None
    right = _Footage(Finder({}), Finder({"Pantheon Rome dome": [rome]}))
    assert right.shot(0, 5, "Pantheon Rome dome", "", _words("Pantheon Rome dome"), named=True).clip.name == "dome.jpg"


def test_description_lists_cited_sources_and_one_stock_line(tmp_path):
    import json

    from autopilot.models import Claim, Section, Short, Source
    from autopilot.package import write_package

    script = Script("t", "T", "Desc", [], "TH", [Section("n", "q", [Claim("c", "http://a", "q")])], [Short("a b")])
    clips = [
        Clip(Path("p1.mp4"), "https://pixabay.com/videos/id-1/", "Ann"),
        Clip(Path("p2.mp4"), "https://pixabay.com/videos/id-2/", "Bob"),
        Clip(Path("c.jpg"), "https://commons.wikimedia.org/wiki/File:C.jpg", "Cy (CC BY-SA 4.0, Wikimedia Commons)"),
        Clip(Path("d.jpg"), "https://commons.wikimedia.org/?curid=1", "Di (Public domain, Wikimedia Commons)"),
        Clip(Path("e.jpg"), "https://commons.wikimedia.org/?curid=2", "Ed (CC0, Wikimedia Commons)"),
    ]
    write_package(tmp_path, script, [Source("http://a", "A", "t"), Source("http://b", "B", "t")], clips, [])
    description = json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8"))["description"]
    assert "Sources:\nhttp://a\n" in description and "http://b" not in description
    assert "Stock media: Pixabay" in description and "Ann" not in description and "Bob" not in description
    assert "Cy (CC BY-SA 4.0, Wikimedia Commons) - https://commons.wikimedia.org/wiki/File:C.jpg" in description
    # public domain and CC0 need no credit: one shared line, after the credits that are required
    assert "Di" not in description and "Ed (" not in description
    assert description.endswith("File:C.jpg\nStock media: Pixabay\nPublic domain images: Wikimedia Commons")


# --- never a card: the last resorts (AI picture, earlier clip again, any clip, card only with no clip at all) ---

def _ai(clip=None, log=None):
    def find(query, words, used):
        if log is not None:
            log.append(query)
        return clip
    return find


def test_last_resort_a_ai_picture_without_person_words():
    log = []
    footage = _Footage(Finder({}), None, None, _ai(_clip("ai.jpg", {"harbour", "storm"}), log))
    shot = footage.shot(0, 5, "sailors in harbour storm", "", _words("sailors in harbour storm"))
    assert shot.clip.name == "ai.jpg" and log == ["in harbour storm"] and sum(footage.fallbacks.values()) == 0
    # fewer than two strong words left, or no AI finder: not asked
    log.clear()
    footage.shot(5, 10, "sailors in storm", "", _words("sailors in storm"))
    assert log == []


def test_last_resort_b_earlier_clip_with_most_overlap_even_if_shown():
    finder = Finder({
        "ship lock": [_clip("a.jpg", {"ship", "lock"}, seconds=1e9)],
        "jungle": [_clip("b.jpg", {"jungle"}, seconds=1e9)],
        "river": [_clip("c.jpg", {"river"}, seconds=1e9)],
    })
    footage = _Footage(finder)
    for i, q in enumerate(("ship lock", "jungle", "river")):
        footage.shot(i * 5, i * 5 + 5, q, "", _words(q))
    shot = footage.shot(15, 20, "ship far away", "", _words("ship far away"))  # nothing new; a.jpg is the best match
    assert shot.clip.name == "a.jpg" and footage.fallbacks["reused"] == 1
    again = footage.shot(20, 25, "ship far away", "", _words("ship far away"))  # a.jpg was just shown: another one
    assert again.clip.name != "a.jpg" and sum(footage.fallbacks.values()) == 2


def test_last_resort_video_continues_or_restarts():
    finder = Finder({
        "ship lock": [_clip("a.mp4", {"ship", "lock"}, seconds=12)], "jungle": [_clip("b.mp4", {"jungle"}, seconds=5)],
        "river": [_clip("c.mp4", {"river"}, seconds=5)], "dam": [_clip("d.mp4", {"dam", "wall"}, seconds=12)],
    })
    footage = _Footage(finder)
    footage.shot(0, 10, "ship lock", "", _words("ship lock"))  # a.mp4: 2 s left
    footage.shot(10, 15, "dam", "", _words("dam"))  # d.mp4: 7 s left
    footage.shot(15, 20, "jungle", "", _words("jungle"))
    first = footage.shot(20, 28, "ship unknown", "", _words("ship unknown"))  # only 2 s of a.mp4 left: restarts from 0
    footage.shot(28, 33, "river", "", _words("river"))
    second = footage.shot(33, 38, "wall unknown", "", _words("wall unknown"))  # 7 s left of d.mp4: continues at 5
    assert (first.clip.name, first.offset, second.clip.name, second.offset) == ("a.mp4", 0, "d.mp4", 5)


def test_a_clip_is_never_shown_twice_in_a_row_or_more_than_twice():
    finder = Finder({"ship lock": [_clip("a.jpg", {"ship", "lock"}, seconds=1e9)], "jungle": [_clip("b.jpg", {"jungle"}, seconds=1e9)]})
    footage = _Footage(finder)
    names = [footage.shot(i * 5, i * 5 + 5, q, "", _words(q)).clip for i, q in enumerate(("ship lock", "jungle", "ship far", "ship far", "ship far"))]
    names = [n.name if n else None for n in names]
    assert names == ["a.jpg", "b.jpg", "a.jpg", "b.jpg", None]  # a and b twice each, never twice in a row; then a card
    assert footage.uses == {"a.jpg": 2, "b.jpg": 2}


def test_last_resort_c_any_other_clip():
    finder = Finder({"ship lock": [_clip("a.mp4", {"ship", "lock"})], "jungle": [_clip("b.mp4", {"jungle"}, seconds=5)]})
    footage = _Footage(finder)
    footage.shot(0, 5, "ship lock", "", _words("ship lock"))
    footage.shot(5, 10, "jungle", "", _words("jungle"))
    shot = footage.shot(10, 15, "volcano crater", "", _words("volcano crater"))  # shares nothing: still not a card
    assert shot.clip.name == "a.mp4" and footage.fallbacks["any_earlier"] == 1  # not b.mp4, which is on screen


def test_last_resort_d_card_only_without_any_clip():
    footage = _Footage(Finder({}))
    assert footage.shot(0, 5, "volcano crater", "", _words("volcano crater")).clip is None
    assert footage.fallbacks == {'reused': 0, 'any_earlier': 0, 'card': 1} and footage.weak


PICTURES = 30


def test_run_reports_pictures_issue_and_shorts_have_no_card(tmp_path, monkeypatch):
    import autopilot.pipeline as pipeline
    from fakes import FakeLLM
    from test_pipeline import ANSWERS, FakeVoice, run

    seen = []
    real = pipeline.render_window

    def spy(narration, a, b, shots, overlays, srt, out, vertical=False, **kw):
        seen.append((vertical, [s.clip for s in shots], overlays))
        return real(narration, a, b, shots, overlays, srt, out, vertical=vertical, **kw)

    monkeypatch.setattr(pipeline, "render_window", spy)
    from PIL import Image
    pictures = []
    for n in range(PICTURES):
        pictures.append(tmp_path / f"c{n}.jpg")
        Image.new("RGB", (320, 240), (10, 20, 30 + n)).save(pictures[-1])
    calls = []

    def find(query, words, used):  # a few different pictures, then nothing
        calls.append(query)
        return Clip(pictures[len(calls) - 1], "http://x/1", "a", 1e9, frozenset(words)) if len(calls) <= PICTURES else None

    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), FakeVoice(), find)
    shorts = [s for s in seen if s[0]]
    assert shorts and all(c is not None for _, clips, _ in shorts for c in clips)  # end card runs over a picture
    assert all(o.style != "card" or o.text == pipeline.END_CARD_TEXT for _, _, ovs in seen for o in ovs)
    counts = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["picture_fallbacks"]
    assert counts["card"] == 0 and counts["reused"] + counts["any_earlier"] > 5
    assert any("fell back to a picture" in i.detail for i in issues)  # more than 5 repeats are reported


def test_commons_preview_uses_the_standard_330_width():
    from autopilot.images import THUMB_WIDTH, _small

    assert _small(f"https://upload.wikimedia.org/x/{THUMB_WIDTH}px-a.jpg") == "https://upload.wikimedia.org/x/330px-a.jpg"
