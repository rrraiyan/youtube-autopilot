"""Openverse, Pixabay and Pexels photos and The Met, from recorded sample answers (tests/fixtures)."""
import json
from pathlib import Path

import httpx

from autopilot import __main__ as cli
from autopilot import archives
from autopilot.images import STILL_SECONDS, pick_image
from autopilot.models import Clip
from autopilot.package import _shared_credit

FIXTURES = Path(__file__).parent / "fixtures"


def sample(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_openverse_keeps_commercial_licences_only(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(200, json=sample("openverse_sample.json"))

    records = archives.openverse_search("lighthouse storm", tmp_path, client(handler))
    assert len(records) == 1 and "license_type=commercial%2Cmodification" in str(seen[0])
    r = records[0]
    assert r["author"] == "Ralf Junghanns" and r["licence"] == "CC BY-SA 3.0" and r["site"] == "Openverse"
    assert r["page_url"].startswith("https://commons.wikimedia.org/") and {"lighthouse", "storm"} <= r["words"]
    archives.openverse_search("lighthouse storm", tmp_path, client(handler))
    assert len(seen) == 1  # second call comes from the cache
    assert not archives.openverse_ok("by-nc-sa") and not archives.openverse_ok("by-nd") and not archives.openverse_ok("nc")
    assert all(archives.openverse_ok(c) for c in ("by", "by-sa", "cc0", "pdm"))


def test_pixabay_photos_parse_and_skip_small(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.url)
        return httpx.Response(200, json=sample("pixabay_photo_sample.json"))

    records = archives.pixabay_photo_search("lighthouse storm", tmp_path, "SECRET", client(handler))
    assert [r["author"] for r in records] == ["suju-foto"]
    assert "image_type=photo" in str(seen[0]) and "safesearch=true" in str(seen[0])
    assert records[0]["page_url"].startswith("https://pixabay.com/") and "thunderstorm" in records[0]["words"]
    assert archives.pixabay_photo_search("lighthouse", tmp_path, "", client(handler)) == []  # no key, no search


def test_pexels_photos_need_key_and_send_it_in_header(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=sample("pexels_sample.json"))

    records = archives.pexels_photo_search("lighthouse storm", tmp_path, "K", client(handler))
    assert seen[0].headers["Authorization"] == "K" and seen[0].headers["User-Agent"] == archives.AGENT
    assert records[0]["url"].endswith("?w=940") and records[0]["author"] == "Jane Doe" and "lighthouse" in records[0]["words"]
    assert archives.pexels_photo_search("x", tmp_path, "", client(handler)) == []


def test_met_keeps_public_domain_with_picture(tmp_path):
    data = sample("met_sample.json")

    def handler(request):
        if request.url.path.endswith("/v1.1/search"):
            return httpx.Response(200, json=data["search"])
        return httpx.Response(200, json=data["objects"][request.url.path.rsplit("/", 1)[1]])

    records = archives.met_search("sea storm", tmp_path, client(handler))
    assert [r["author"] for r in records] == ["Joseph Vernet"]  # not public domain / no picture: dropped
    assert records[0]["licence"] == "Public domain" and records[0]["page_url"].endswith("/811690")
    clip = pick_image(records, {"storm"}, set(), tmp_path, client(lambda r: httpx.Response(200, content=b"x")))
    assert _shared_credit(clip) == "Public domain images: museum collections"


def test_errors_give_empty_list(tmp_path):
    bad = client(lambda r: httpx.Response(500))
    assert archives.openverse_search("x", tmp_path, bad) == []
    assert archives.met_search("x", tmp_path, bad) == []
    assert archives.pixabay_photo_search("x", tmp_path, "k", bad) == []


def test_image_finder_order_and_keys(tmp_path, monkeypatch):
    order = []
    monkeypatch.setattr(cli, "search_images", lambda *a: order.append("commons") or [])
    monkeypatch.setattr(archives, "openverse_search", lambda *a: order.append("openverse") or [])
    monkeypatch.setattr(archives, "pixabay_photo_search", lambda *a: order.append("pixabay") or [])
    monkeypatch.setattr(archives, "pexels_photo_search", lambda *a: order.append("pexels") or [])
    monkeypatch.setattr(archives, "met_search", lambda *a: order.append("met") or [])
    cli.image_finder(tmp_path, None, None, {"PIXABAY_API_KEY": "a", "PEXELS_API_KEY": "b"})("moon", {"moon"}, set())
    assert order == ["commons", "openverse", "pixabay", "pexels", "met"]
    order.clear()
    cli.image_finder(tmp_path, None)("moon", {"moon"}, set())
    assert order == ["commons", "openverse", "met"]  # the keyed sources need their key


def test_stock_media_credit_covers_photos():
    clip = Clip(Path("p.jpg"), "https://pixabay.com/photos/x-1/", "u (Pixabay Content Licence, Pixabay)", STILL_SECONDS)
    assert _shared_credit(clip) == "Stock media: Pixabay"
    pexels = Clip(Path("q.jpg"), "https://www.pexels.com/photo/x-1/", "j (Pexels licence, Pexels)", STILL_SECONDS)
    assert _shared_credit(pexels) == "Stock media: Pexels"
    ov = Clip(Path("o.jpg"), "https://flickr.com/x", "Ann (CC BY 2.0, Openverse)", STILL_SECONDS)
    assert _shared_credit(ov) is None  # CC BY keeps its own line
