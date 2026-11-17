import json

import httpx

from autopilot.footage import Candidate, pick_clip, pixabay_candidates


def _hit(n, tags, duration=20, ai=False, width=1920):
    return {
        "id": n, "pageURL": f"https://pixabay.com/videos/id-{n}/", "user": f"user{n}", "tags": tags,
        "duration": duration, "isAiGenerated": ai, "isLowQuality": False,
        "videos": {
            "large": {"url": f"https://cdn/{n}_large.mp4", "width": 3840},
            "small": {"url": f"https://cdn/{n}_small.mp4", "width": width},
            "tiny": {"url": "", "width": 1280},
        },
    }


def _client(hits, seen):
    def handler(request):
        seen.append(str(request.url))
        if "cdn" in request.url.host:
            return httpx.Response(200, content=b"video")
        return httpx.Response(200, json={"hits": hits})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_pixabay_candidates_skip_ai_clips_and_pick_up_to_1920(tmp_path):
    seen = []
    found = pixabay_candidates("ship", tmp_path, "key", _client([_hit(1, "ship, sea"), _hit(2, "ship", ai=True)], seen))
    assert [c.key for c in found] == ["pixabay_1.mp4"]
    assert found[0].url == "https://cdn/1_small.mp4"
    assert found[0].tags == {"ship", "sea"}
    assert "per_page=20" in seen[0]


def test_pixabay_candidates_errors_return_empty_and_hide_key(tmp_path, capsys):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert pixabay_candidates("ship", tmp_path, "secret-key", client) == []
    out = capsys.readouterr()
    assert "secret-key" not in out.out + out.err


def test_search_cache_is_separate_from_old_five_hit_cache(tmp_path):
    seen = []
    pixabay_candidates("ship", tmp_path, "key", _client([_hit(1, "ship")], seen))
    pixabay_candidates("ship", tmp_path, "key", _client([_hit(1, "ship")], seen))
    assert len(seen) == 1  # second search served from cache
    assert len(list(tmp_path.glob("pixabay_search_*.json"))) == 1


def _cand(n, tags, seconds=20.0):
    return Candidate(f"pixabay_{n}.mp4", set(tags), seconds, f"https://cdn/{n}.mp4", f"page{n}", f"user{n}")


def test_pick_prefers_matching_tags_and_skips_used(tmp_path):
    seen = []
    client = _client([], seen)
    cands = [_cand(1, ["city"]), _cand(2, ["ship", "lock"]), _cand(3, ["ship"])]
    clip = pick_clip(cands, {"ship", "lock"}, set(), tmp_path, client)
    assert clip.path.name == "pixabay_2.mp4" and clip.seconds == 20.0
    clip = pick_clip(cands, {"ship", "lock"}, {"pixabay_2.mp4"}, tmp_path, client)
    assert clip.path.name == "pixabay_3.mp4"
    assert pick_clip(cands, set(), {"pixabay_1.mp4", "pixabay_2.mp4", "pixabay_3.mp4"}, tmp_path, client) is None


def test_pick_skips_clips_too_short(tmp_path):
    clip = pick_clip([_cand(1, [], seconds=3), _cand(2, [])], set(), set(), tmp_path, _client([], []))
    assert clip.path.name == "pixabay_2.mp4"


def test_pick_tries_next_when_download_fails(tmp_path):
    def handler(request):
        return httpx.Response(404) if "1.mp4" in str(request.url) else httpx.Response(200, content=b"v")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    clip = pick_clip([_cand(1, ["a"]), _cand(2, [])], {"a"}, set(), tmp_path, client)
    assert clip.path.name == "pixabay_2.mp4"
    assert not (tmp_path / "pixabay_1.mp4").exists()
