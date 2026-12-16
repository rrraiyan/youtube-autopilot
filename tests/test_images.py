from pathlib import Path

import httpx

from autopilot.images import allowed_licence, pick_image, search
from autopilot.models import Clip
from autopilot.pipeline import _Footage, _names


def test_only_licences_without_conditions_on_the_video():
    for ok in ("pd", "PD-old", "cc0", "cc-by-4.0", "cc-by-2.0", "Public domain"):
        assert allowed_licence(ok), ok
    # changed with Step 1: share-alike (cc-by-sa) photos are now allowed, see test_cc_by_sa_allowed
    for no in ("cc-by-nc-2.0", "cc-by-nc-sa-4.0", "cc-by-nd-3.0", "", "gfdl"):
        assert not allowed_licence(no), no


def test_cc_by_sa_allowed():
    assert allowed_licence("cc-by-sa-4.0") and allowed_licence("CC-BY-SA-3.0")


def _page(n, title, licence="cc-by-4.0", width=2000, mime="image/jpeg", description=""):
    return {
        "title": f"File:{title}", "index": n,
        "imageinfo": [{
            "url": f"https://upload/{n}.jpg", "thumburl": f"https://thumb/{n}.jpg", "descriptionurl": f"https://commons/{n}",
            "width": width, "height": 1200, "mime": mime,
            "extmetadata": {
                "License": {"value": licence}, "LicenseShortName": {"value": licence.upper()},
                "Artist": {"value": f"<a href='x'>Author {n}</a>"}, "ImageDescription": {"value": description},
            },
        }],
    }


def _client(pages):
    def handler(request):
        if "thumb" in request.url.host:
            return httpx.Response(200, content=b"jpg")
        return httpx.Response(200, json={"query": {"pages": {str(i): p for i, p in enumerate(pages)}}})
    return httpx.Client(transport=httpx.MockTransport(handler))


# changed with Step 1: the filtered-out photo is now cc-by-nc, since cc-by-sa is allowed
def test_search_filters_licence_size_and_type(tmp_path):
    pages = [
        _page(1, "Gatun Lake.jpg"), _page(2, "Gatun Lake NC.jpg", licence="cc-by-nc-4.0"),
        _page(3, "Small.jpg", width=400), _page(4, "Map.svg", mime="image/svg+xml"),
    ]
    found = search("Gatun Lake", tmp_path, _client(pages))
    assert [r["page_url"] for r in found] == ["https://commons/1"]
    assert found[0]["author"] == "Author 1"


def test_commons_is_asked_for_forty_results(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.url.params.get("gsrlimit"))
        return httpx.Response(200, json={"query": {"pages": {}}})

    search("Gatun Lake", tmp_path, httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen == ["40"]


def test_title_beats_a_description_that_only_mentions_the_place(tmp_path):
    pages = [
        _page(1, "Bradypus.jpg", description="A sloth seen near Gatun Lake, Panama"),
        _page(2, "Canal - Lake Gatun.jpg"),
    ]
    client = _client(pages)
    clip = pick_image(search("Gatun Lake", tmp_path, client), {"gatun", "lake"}, set(), tmp_path, client)
    assert clip.page_url == "https://commons/2"
    assert "CC-BY-4.0" in clip.author and "Wikimedia Commons" in clip.author


def test_search_errors_give_nothing(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    assert search("Gatun Lake", tmp_path, client) == []


def test_names_marks_specific_things():
    assert _names("Gatun Lake from above") and _names("ship in the Miraflores Locks") and _names("Panama")
    assert not _names("ship rising in canal lock") and not _names("Engineers construction")


def test_named_thing_gets_stock_video_first_and_photo_shown_once():
    photo = Clip(Path("p.jpg"), "page", "a", 1e9, frozenset({"gatun", "lake"}))
    video = Clip(Path("v.mp4"), "page", "b", 30.0, frozenset({"gatun", "lake"}))
    footage = _Footage(lambda q, w, used: video if "v.mp4" not in used else None,
                       lambda q, w, used: photo if "p.jpg" not in used else None)
    first = footage.shot(0, 5, "Gatun Lake", "lake", {"gatun", "lake"}, named=True)
    second = footage.shot(5, 10, "Gatun Lake", "lake", {"gatun", "lake"}, named=True)
    third = footage.shot(10, 15, "Gatun Lake", "lake", {"gatun", "lake"}, named=True)
    # stock video comes first; it cannot run on right after itself, so the photo follows, then the video again (the long video never crops)
    assert [s.clip.name for s in (first, second, third)] == ["v.mp4", "p.jpg", "v.mp4"]
    assert first.crop is None and second.crop is None and third.crop is None
