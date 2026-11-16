import httpx

from autopilot.footage import find_clip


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
