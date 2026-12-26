"""Maps, NASA, AI illustrations and their order in the picture chooser (quality plan, Step 3)."""
import base64
import io
import json
from pathlib import Path

import httpx
from PIL import Image

from autopilot import aiimage, nasa, usage
from autopilot.images import STILL_SECONDS, pick_image
from autopilot.models import Clip
from autopilot.pipeline import _ai_ok, _Footage


def _clip(name, tags=("moon",)):
    return Clip(Path(name), f"https://x/{name}", "a", STILL_SECONDS, frozenset(tags))


def _jpeg() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buf, "JPEG")
    return base64.b64encode(buf.getvalue()).decode()


# --- NASA ---

def _item(n, title, links, **data):
    return {"data": [{"nasa_id": f"id{n}", "title": title, "media_type": "image", "description": "", "center": "JSC",
                      "keywords": ["Moon"], **data}], "links": links}


def _link(size, width, bytes_=100000):
    return {"href": f"https://assets/id~{size}.jpg", "width": width, "size": bytes_, "render": "image"}


def test_nasa_picks_large_jpeg(tmp_path):
    items = [
        _item(1, "Full Moon", [_link("small", 400), _link("large", 1463), _link("orig", 3000)], secondary_creator="NASA/JPL"),
        _item(2, "Small Moon", [_link("large", 600), _link("orig", 800)]),  # too small: skipped
        _item(3, "Moon big original", [_link("large", 900), _link("orig", 4000, 30_000_000)]),  # too heavy: skipped
        _item(4, "Moon original only", [_link("large", 900), _link("orig", 4000, 5_000_000)]),
    ]
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.host == "assets":
            return httpx.Response(200, content=b"jpg")
        return httpx.Response(200, json={"collection": {"items": items}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    records = nasa.search("moon", tmp_path, client)
    assert [r["url"] for r in records] == ["https://assets/id~large.jpg", "https://assets/id~orig.jpg"]
    assert "media_type=image" in seen[0]
    clip = pick_image(records, {"moon"}, set(), tmp_path, client)
    assert clip.author.startswith("NASA/JPL") and "NASA Image and Video Library" in clip.author
    assert clip.page_url == "https://images.nasa.gov/details/id1" and clip.seconds == STILL_SECONDS
    nasa.search("moon", tmp_path, client)
    assert len([u for u in seen if "images-api" in u]) == 1  # second search from the cache


def test_nasa_outage_gives_empty(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    assert nasa.search("moon", tmp_path, client) == []


# --- AI images ---

def test_ai_image_saved_and_cached(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"result": {"image": _jpeg()}, "success": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    path = aiimage.generate("a calm sea", tmp_path, client, "acct", "tok")
    assert path.exists() and path.parent == tmp_path / "ai"
    assert Image.open(path).size == (8, round(8 * (1 - aiimage.TRIM)))  # the bottom strip, where fake watermarks go, is cut
    sent = json.loads(seen[0].content)
    assert set(sent) == {"prompt"} and sent["prompt"].startswith("a calm sea") and "no text" in sent["prompt"]
    assert seen[0].headers["authorization"] == "Bearer tok" and "/accounts/acct/ai/run/" in str(seen[0].url)
    assert aiimage.generate("a calm sea", tmp_path, client, "acct", "tok") == path
    assert len(seen) == 1
    for prompt in ("a hill", "a road"):
        aiimage.generate(prompt, tmp_path, client, "acct", "tok")
    pictures = next(u for u in usage.today() if u["label"] == "Pictures")
    assert pictures["used"] == 2  # three simple pictures cost what one and a half painted ones do


def test_ai_image_plain_response_shape_works(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"image": _jpeg()})))
    assert aiimage.generate("a calm sea", tmp_path, client, "a", "t") is not None


def test_ai_image_error_gives_none(tmp_path, capsys):
    for response in (httpx.Response(500), httpx.Response(200, json={"image": "!!notbase64"}), httpx.Response(200, text="x")):
        client = httpx.Client(transport=httpx.MockTransport(lambda r, response=response: response))
        assert aiimage.generate("a calm sea", tmp_path, client, "a", "secret-token") is None
    out = capsys.readouterr()
    assert "secret-token" not in out.out + out.err


# --- the picture order ---

def _calls():
    log = []

    def finder(kind, result=None):
        def find(query, words=frozenset(), used=frozenset()):
            log.append((kind, query))
            return result
        return find
    return log, finder


def test_ai_never_used_for_named_shot():
    log, f = _calls()
    footage = _Footage(f("video"), f("photo"), f("map"), f("ai", _clip("ai.jpg")))
    shot = footage.shot(0, 3, "Gatun Lake", "lake", {"gatun"}, named=True, ai_ok=True)
    assert shot.clip is None and all(kind != "ai" for kind, _ in log)


def test_ai_after_stock_and_before_photo_for_general_scene():
    log, f = _calls()
    footage = _Footage(f("video"), f("photo"), f("map"), f("ai", _clip("ai.jpg")))
    assert footage.shot(0, 3, "calm sea", "sea", {"sea"}, named=False, ai_ok=True).clip.name == "ai.jpg"
    assert [k for k, _ in log] == ["video", "ai"]
    log.clear()
    _Footage(f("video"), f("photo"), f("map"), f("ai", _clip("ai2.jpg"))).shot(0, 3, "calm sea", "sea", {"sea"}, named=False)
    assert "ai" not in [k for k, _ in log]  # ai_ok False: never asked


def test_ai_ok_rules():
    assert _ai_ok("calm sea at dawn") and _ai_ok("ship in lock")
    assert not _ai_ok("Gatun Lake") and not _ai_ok("crowd cheering") and not _ai_ok("two men rowing")
    assert not _ai_ok("soldiers marching") and not _ai_ok("")


def test_map_prefix_triggers_map():
    log, f = _calls()
    footage = _Footage(f("video"), f("photo"), f("map", _clip("egypt.png")))
    shot = footage.shot(0, 3, "map: Egypt", "egypt", {"egypt"})
    assert shot.clip.name == "egypt.png" and log == [("map", "Egypt")]
    # a map may be shown again later; it is credited once
    footage.shot(3, 6, "MAP: Egypt", "egypt", {"egypt"})
    assert len(footage.clips) == 1


def test_unknown_map_is_searched_as_named_photo():
    log, f = _calls()
    _Footage(f("video"), f("photo", _clip("p.jpg", {"narnia"})), f("map")).shot(0, 3, "map: Narnia", "x", {"narnia"})
    assert log == [("map", "Narnia"), ("video", "Narnia"), ("photo", "Narnia")]  # a named thing: stock video first, then the photo


def test_science_tries_nasa_first(tmp_path, monkeypatch):
    from autopilot import __main__ as cli
    from autopilot.profile import load_profile

    order = []
    monkeypatch.setattr(cli.nasa, "search", lambda *a: order.append("nasa") or [])
    monkeypatch.setattr(cli, "search_images", lambda *a: order.append("commons") or [])
    cli.image_finder(tmp_path, None, load_profile("science"))("moon", {"moon"}, set())
    cli.image_finder(tmp_path, None, load_profile("history"))("moon", {"moon"}, set())
    assert order == ["nasa", "commons", "commons"]


def test_ai_ok_blocks_occupations_groups_and_plurals():
    for text in ("legionaries marching", "pharaoh on a throne", "fishermen at dawn", "a nurse smiling", "hands holding",
                 "family at table", "troops in a field", "silhouette of a tree", "astronauts floating"):
        assert not _ai_ok(text), text
    assert _ai_ok("calm sea at dawn")


def test_description_shortens_authors_and_reports_too_long(tmp_path):
    from autopilot.models import Script, Section, Short, Source
    from autopilot.package import write_package

    script = Script("t", "T", "Desc", ["x"], "TH", [Section("n", "q", [])], [Short("a b", "")])
    clip = Clip(Path("a.jpg"), "https://x/a", "A" * 200, 5.0, frozenset())
    issues = []
    write_package(tmp_path / "ok", script, [Source("http://a", "A", "t")], [clip], issues)
    description = json.loads((tmp_path / "ok" / "metadata.json").read_text(encoding="utf-8"))["description"]
    assert "A" * 79 + "… - https://x/a" in description and "A" * 80 not in description and not issues
    script.description = "d" * 5000
    write_package(tmp_path / "long", script, [], [], issues)
    assert [i.check for i in issues] == ["limits"]



def test_a_long_credit_list_is_grouped_by_creator_and_every_link_goes_to_credits_txt(tmp_path):
    from autopilot.models import Script, Section, Short
    from autopilot.package import write_package

    script = Script("t", "T", "Desc", ["x"], "TH", [Section("n", "q", [])], [Short("a b", "")])
    clips = [Clip(Path(f"p{n}.jpg"), f"https://www.flickr.com/photos/{n:060d}", "ell brown (CC BY 2.0, Openverse)", 5.0, frozenset())
             for n in range(80)]
    issues = []
    write_package(tmp_path, script, [], clips, issues, music="Rising Tide - Kevin MacLeod (incompetech.com) CC BY 4.0.mp3")
    description = json.loads((tmp_path / "metadata.json").read_text(encoding="utf-8"))["description"]
    assert "ell brown (CC BY 2.0, Openverse) x80" in description and "flickr" not in description and not issues
    assert description.endswith("Music: Rising Tide - Kevin MacLeod (incompetech.com) CC BY 4.0")
    full = (tmp_path / "credits.txt").read_text(encoding="utf-8")
    assert full.count("flickr.com") == 80 and "Music: Rising Tide" in full

def test_ai_finder_stops_after_two_failures_in_a_row(tmp_path, monkeypatch):
    from autopilot.__main__ import ai_finder

    calls = []
    monkeypatch.setattr(aiimage, "generate", lambda *a: calls.append(a[0]))
    find = ai_finder({"CLOUDFLARE_ACCOUNT_ID": "a", "CLOUDFLARE_AI_TOKEN": "t"}, tmp_path, None)
    assert [find(q) for q in ("a", "b", "c", "d")] == [None] * 4
    assert calls == ["a", "b"]


def test_music_folder_is_anchored_to_the_repo():
    from autopilot.__main__ import MUSIC

    assert MUSIC.is_absolute() and MUSIC.name == "music" and (MUSIC.parent / "playbook.md").is_file()


def test_ai_picture_uses_the_profile_style_and_its_own_cache_file(tmp_path):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["prompt"])
        return httpx.Response(200, json={"result": {"image": _jpeg()}, "success": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    style = "documentary photo, photo-real, natural light, no text, no watermark"
    photo = aiimage.generate("a calm sea", tmp_path, client, "a", "t", style)
    plain = aiimage.generate("a calm sea", tmp_path, client, "a", "t")
    assert photo != plain and seen[0] == f"a calm sea, {style}" and "painterly" in seen[1]
