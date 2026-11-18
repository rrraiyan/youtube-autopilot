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
    assert "Stock video: Pixabay" in description and "Ann" not in description and "Bob" not in description
    assert "Cy (CC BY-SA 4.0, Wikimedia Commons) - https://commons.wikimedia.org/wiki/File:C.jpg" in description
    # public domain and CC0 need no credit: one shared line, after the credits that are required
    assert "Di" not in description and "Ed (" not in description
    assert description.endswith("File:C.jpg\nStock video: Pixabay\nPublic domain images: Wikimedia Commons")
