"""Photos of named things: a near miss from one source must not end the search, and the name alone is searched when the whole
description finds nothing. What may be used is unchanged: the name and the subject must both be in the photo's words."""
from pathlib import Path

import pytest

import autopilot.__main__ as cli
from autopilot.models import Clip
from autopilot.pipeline import _by_name, _Footage, _words

QUERY = "Chandra X-ray Observatory control room"


def _photo(key, words):
    return {"key": key, "words": _words(words), "title_words": _words(words), "url": "", "page_url": "", "author": "a", "licence": "l"}


@pytest.fixture
def sources(monkeypatch):
    """Two photo sources that answer from a table; the first photo that may be used is returned without a download."""
    table, asked = {"commons": {}, "openverse": {}}, []

    def source(name):
        def search(query, cache, client):
            asked.append((name, query))
            return table[name].get(query, [])
        return search

    def pick(records, words, used, cache, client, describe="", tall=None, avoid=(), fits=None):
        assert describe == QUERY  # the picture check always looks for the whole description
        for r in records:
            if r["key"] not in used and (fits is None or fits(r["words"])):
                return Clip(Path(r["key"]), "", "a", 1e9, frozenset(r["words"]))
        return None

    monkeypatch.setattr(cli, "search_images", source("commons"))
    monkeypatch.setattr(cli.archives, "openverse_search", source("openverse"))
    monkeypatch.setattr(cli.archives, "met_search", lambda *a: [])
    monkeypatch.setattr(cli, "pick_image", pick)
    return table, asked


def _find(tmp_path):
    footage = _Footage(lambda *a: None, cli.image_finder(tmp_path, None))
    return footage._find(QUERY, _words(QUERY), photo=True, names=_words("Chandra Observatory"))


def test_a_near_miss_in_the_first_source_does_not_end_the_search(tmp_path, sources):
    table, _ = sources
    table["commons"][QUERY] = [_photo("miss.jpg", "a control room of a power station")]
    table["openverse"][QUERY] = [_photo("hit.jpg", "Chandra Observatory operations control")]
    assert _find(tmp_path).path.name == "hit.jpg"


def test_the_name_alone_is_searched_when_the_whole_description_finds_nothing(tmp_path, sources):
    table, asked = sources
    table["commons"]["Chandra X-ray Observatory"] = [_photo("model.jpg", "Chandra souvenir"), _photo("hit.jpg", "Chandra X-ray Observatory in space")]
    assert _find(tmp_path).path.name == "hit.jpg"
    assert asked[:3] == [("commons", QUERY), ("openverse", QUERY), ("commons", "Chandra X-ray Observatory")]


def test_a_photo_without_the_name_is_still_refused(tmp_path, sources):
    table, _ = sources
    table["commons"]["Chandra X-ray Observatory"] = [_photo("miss.jpg", "an observatory control room at night")]
    assert _find(tmp_path) is None


@pytest.mark.parametrize("description, name", [
    (QUERY, "Chandra X-ray Observatory"), ("spiral galaxy Messier 101 wide view", "Messier 101"),
    ("rocket launchpad at Kennedy Space Center", "Kennedy Space Center"), ("rocket lifting off at night", ""),
])
def test_the_name_in_a_description(description, name):
    assert _by_name(description) == name
