import httpx

from autopilot.footage import _words, find_clip


def _video(id=1, duration=10, files=None):
    return {
        "id": id,
        "url": f"https://www.pexels.com/video/{id}/",
        "duration": duration,
        "user": {"name": "Ann"},
        "video_files": files
        or [
            {"width": 1280, "file_type": "video/mp4", "link": "https://cdn/720.mp4"},
            {"width": 1920, "file_type": "video/mp4", "link": "https://cdn/1080.mp4"},
            {"width": 3840, "file_type": "video/mp4", "link": "https://cdn/4k.mp4"},
            {"width": 1920, "file_type": "video/webm", "link": "https://cdn/1080.webm"},
        ],
    }


def _client(videos, requests, status=200):
    def handler(request):
        requests.append(request)
        if request.url.host == "api.pexels.com":
            return httpx.Response(status, json={"videos": videos})
        return httpx.Response(200, content=b"video-bytes")

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_picks_widest_file_up_to_1920(tmp_path):
    requests = []
    clip = find_clip("sea", 8, tmp_path, "key", _client([_video()], requests))
    assert requests[-1].url == "https://cdn/1080.mp4"
    assert clip.path == tmp_path / "pexels_1.mp4"
    assert clip.path.read_bytes() == b"video-bytes"
    assert clip.page_url == "https://www.pexels.com/video/1/"
    assert clip.author == "Ann"


def test_cached_clip_not_downloaded_again(tmp_path):
    (tmp_path / "pexels_1.mp4").write_bytes(b"old")
    requests = []
    clip = find_clip("sea", 8, tmp_path, "key", _client([_video()], requests))
    assert [r.url.host for r in requests] == ["api.pexels.com"]
    assert clip.path.read_bytes() == b"old"


def test_no_results_returns_none(tmp_path):
    assert find_clip("sea", 8, tmp_path, "key", _client([], [])) is None


def test_short_video_skipped_and_requirement_capped_at_5(tmp_path):
    videos = [_video(id=1, duration=3), _video(id=2, duration=6)]
    clip = find_clip("sea", 60, tmp_path, "key", _client(videos, []))
    assert clip.path.name == "pexels_2.mp4"
    assert find_clip("sea", 60, tmp_path, "key", _client([_video(duration=3)], [])) is None


def test_http_error_returns_none(tmp_path):
    assert find_clip("sea", 8, tmp_path, "key", _client([_video()], [], status=500)) is None


def test_key_sent_in_authorization_header(tmp_path):
    requests = []
    find_clip("sea", 8, tmp_path, "secret-key", _client([_video()], requests))
    assert requests[0].headers["Authorization"] == "secret-key"
    assert requests[0].url.params["query"] == "sea"
    assert requests[0].url.params["orientation"] == "landscape"


def test_null_width_is_skipped(tmp_path):
    files = [
        {"width": None, "file_type": "video/mp4", "link": "https://cdn/null.mp4"},
        {"width": 1280, "file_type": "video/mp4", "link": "https://cdn/720.mp4"},
    ]
    requests = []
    clip = find_clip("sea", 8, tmp_path, "key", _client([_video(files=files)], requests))
    assert requests[-1].url == "https://cdn/720.mp4"
    assert clip is not None


def test_interrupted_download_leaves_no_final_file(tmp_path):
    def handler(request):
        if request.url.host == "api.pexels.com":
            return httpx.Response(200, json={"videos": [_video()]})
        raise httpx.ReadError("connection dropped")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert find_clip("sea", 8, tmp_path, "key", client) is None
    assert not (tmp_path / "pexels_1.mp4").exists()


import json
import os
import time

from autopilot.footage import find_clip_pixabay


def _hit(id=7, duration=10, videos=None, tags=None):
    hit = {
        "id": id,
        "pageURL": f"https://pixabay.com/videos/id-{id}/",
        "duration": duration,
        "user": "Bob",
        "videos": videos
        or {
            "large": {"url": "https://cdn/4k.mp4", "width": 3840, "height": 2160, "size": 1},
            "medium": {"url": "https://cdn/1080.mp4", "width": 1920, "height": 1080, "size": 1},
            "small": {"url": "https://cdn/720.mp4", "width": 1280, "height": 720, "size": 1},
            "tiny": {"url": "https://cdn/360.mp4", "width": 640, "height": 360, "size": 1},
        },
    }
    if tags is not None:
        hit["tags"] = tags
    return hit


def _pix_client(hits, requests, status=200):
    def handler(request):
        requests.append(request)
        if request.url.host == "pixabay.com":
            return httpx.Response(status, json={"hits": hits})
        return httpx.Response(200, content=b"video-bytes")

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_pixabay_picks_widest_rendition_up_to_1920(tmp_path):
    requests = []
    clip = find_clip_pixabay("sea", 8, tmp_path, "secret-key", _pix_client([_hit()], requests))
    assert requests[-1].url == "https://cdn/1080.mp4"
    assert requests[0].url.params["key"] == "secret-key"
    assert requests[0].url.params["q"] == "sea"
    assert requests[0].url.params["per_page"] == "20"
    assert requests[0].url.params["safesearch"] == "true"
    assert clip.path == tmp_path / "pixabay_7.mp4"
    assert clip.path.read_bytes() == b"video-bytes"
    assert clip.page_url == "https://pixabay.com/videos/id-7/"
    assert clip.author == "Bob"


def test_pixabay_skips_empty_large_url(tmp_path):
    videos = {
        "large": {"url": "", "width": 1920, "height": 1080, "size": 0},
        "medium": {"url": "https://cdn/720.mp4", "width": 1280, "height": 720, "size": 1},
    }
    requests = []
    clip = find_clip_pixabay("sea", 8, tmp_path, "k", _pix_client([_hit(videos=videos)], requests))
    assert requests[-1].url == "https://cdn/720.mp4"
    assert clip is not None


def test_pixabay_cached_clip_not_downloaded_again(tmp_path):
    (tmp_path / "pixabay_7.mp4").write_bytes(b"old")
    requests = []
    clip = find_clip_pixabay("sea", 8, tmp_path, "k", _pix_client([_hit()], requests))
    assert [r.url.host for r in requests] == ["pixabay.com"]
    assert clip.path.read_bytes() == b"old"


def test_pixabay_search_cached_for_24_hours(tmp_path):
    requests = []
    client = _pix_client([_hit()], requests)
    assert find_clip_pixabay("sea", 8, tmp_path, "secret", client) is not None
    searches = [r for r in requests if r.url.host == "pixabay.com"]
    assert len(searches) == 1
    assert find_clip_pixabay("sea", 8, tmp_path, "k", client) is not None
    assert len([r for r in requests if r.url.host == "pixabay.com"]) == 1
    cache = next(tmp_path.glob("pixabay_search_*.json"))
    assert "secret" not in cache.read_text(encoding="utf-8")
    old = time.time() - 25 * 3600
    os.utime(cache, (old, old))
    find_clip_pixabay("sea", 8, tmp_path, "k", client)
    assert len([r for r in requests if r.url.host == "pixabay.com"]) == 2


def test_pixabay_http_error_returns_none(tmp_path):
    assert find_clip_pixabay("sea", 8, tmp_path, "k", _pix_client([_hit()], [], status=500)) is None


def test_pixabay_no_hits_returns_none(tmp_path):
    assert find_clip_pixabay("sea", 8, tmp_path, "k", _pix_client([], [])) is None


def test_words_lowercases_drops_stopwords_and_stems():
    assert _words("Port cranes, loading the ships!") == {"port", "crane", "loading", "ship"}


def test_pixabay_best_tag_match_wins(tmp_path):
    hits = [_hit(id=1, tags="sea, wave"), _hit(id=2, tags="container ship, port, crane"), _hit(id=3, tags="city")]
    clip = find_clip_pixabay("port crane", 8, tmp_path, "k", _pix_client(hits, []))
    assert clip.path.name == "pixabay_2.mp4"


def test_pixabay_tie_keeps_api_order(tmp_path):
    hits = [_hit(id=1, tags="ship"), _hit(id=2, tags="ship")]
    clip = find_clip_pixabay("ship", 8, tmp_path, "k", _pix_client(hits, []))
    assert clip.path.name == "pixabay_1.mp4"


def test_pixabay_avoid_skips_used_clip(tmp_path):
    hits = [_hit(id=1, tags="port crane"), _hit(id=2, tags="port"), _hit(id=3, tags="sea")]
    clip = find_clip_pixabay("port crane", 8, tmp_path, "k", _pix_client(hits, []), avoid={tmp_path / "pixabay_1.mp4"})
    assert clip.path.name == "pixabay_2.mp4"


def test_pixabay_all_in_avoid_returns_best_anyway(tmp_path):
    hits = [_hit(id=1, tags="sea"), _hit(id=2, tags="port crane")]
    avoid = {tmp_path / "pixabay_1.mp4", tmp_path / "pixabay_2.mp4"}
    clip = find_clip_pixabay("port crane", 8, tmp_path, "k", _pix_client(hits, []), avoid=avoid)
    assert clip.path.name == "pixabay_2.mp4"


def test_pixabay_hit_without_tags_works(tmp_path):
    clip = find_clip_pixabay("port", 8, tmp_path, "k", _pix_client([_hit(id=1)], []))
    assert clip.path.name == "pixabay_1.mp4"


def _slug_video(id, slug):
    v = _video(id=id)
    v["url"] = f"https://www.pexels.com/video/{slug}-{id}/"
    return v


def test_pexels_slug_words_rank_later_video_first(tmp_path):
    videos = [_slug_video(1, "green-forest"), _slug_video(2, "aerial-view-of-a-container-ship")]
    clip = find_clip("container ship", 8, tmp_path, "key", _client(videos, []))
    assert clip.path.name == "pexels_2.mp4"


def test_pexels_avoid_skips_used_clip(tmp_path):
    videos = [_slug_video(1, "container-ship"), _slug_video(2, "cargo-ship")]
    clip = find_clip("container ship", 8, tmp_path, "key", _client(videos, []), avoid={tmp_path / "pexels_1.mp4"})
    assert clip.path.name == "pexels_2.mp4"


def test_pixabay_repeat_beats_unrelated_fresh_clip(tmp_path):
    hits = [_hit(id=1, tags="port crane"), _hit(id=2, tags="city street")]
    clip = find_clip_pixabay("port crane", 8, tmp_path, "k", _pix_client(hits, []), avoid={tmp_path / "pixabay_1.mp4"})
    assert clip.path.name == "pixabay_1.mp4"


def test_pixabay_no_match_at_all_prefers_unused_clip(tmp_path):
    hits = [_hit(id=1, tags="sea"), _hit(id=2, tags="city street")]
    clip = find_clip_pixabay("port crane", 8, tmp_path, "k", _pix_client(hits, []), avoid={tmp_path / "pixabay_1.mp4"})
    assert clip.path.name == "pixabay_2.mp4"
