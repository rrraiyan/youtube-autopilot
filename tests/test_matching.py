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
    finder = Finder({"rare thing": [], "canal": [_clip("c.mp4", {"canal", "water"})]})
    shot = _Footage(finder).shot(0, 5, "rare thing", "canal", _words("canal water rare"))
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
