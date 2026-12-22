import subprocess

import httpx

from autopilot import footage
from autopilot.checks import ffmpeg_exe
from autopilot.footage import Candidate, is_green_screen, pick_clip, shape_rank
from autopilot.images import pick_image
from autopilot.models import Clip
from autopilot.pipeline import _Footage


def _client():
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x")))


def _cand(key, w, h, tags=("ship",)):
    return Candidate(key, set(tags), 10.0, f"https://x/{key}", "page", "a", "", w, h)


def test_shape_rank():
    assert shape_rank(1920, 1080, False) == 0 and shape_rank(1080, 1920, False) == 2
    assert shape_rank(1080, 1920, True) == 0 and shape_rank(1920, 1080, True) == 2
    assert shape_rank(1000, 1000, False) == 0 and shape_rank(1000, 1000, True) == 2  # square counts as wide
    assert shape_rank(0, 0, True) == 1 and shape_rank(1920, 1080, None) == 1


def test_pick_clip_prefers_frame_shape_then_unknown_then_other(tmp_path, monkeypatch):
    monkeypatch.setattr(footage, "is_green_screen", lambda *a: False)
    cands = [_cand("a_tall.mp4", 1080, 1920), _cand("b_unknown.mp4", 0, 0), _cand("c_wide.mp4", 1920, 1080)]
    assert pick_clip(cands, {"ship"}, set(), tmp_path, _client(), tall=False).path.name == "c_wide.mp4"
    assert pick_clip(cands, {"ship"}, set(), tmp_path, _client(), tall=True).path.name == "a_tall.mp4"
    assert pick_clip(cands, {"ship"}, set(), tmp_path, _client()).path.name == "a_tall.mp4"  # no preference: search order
    only_tall = [cands[0], cands[1]]
    assert pick_clip(only_tall, {"ship"}, set(), tmp_path, _client(), tall=False).path.name == "b_unknown.mp4"
    assert pick_clip([cands[0]], {"ship"}, set(), tmp_path, _client(), tall=False).path.name == "a_tall.mp4"  # mismatch still used


def test_pick_image_prefers_frame_shape(tmp_path):
    def rec(key, w, h):
        return {"key": key, "url": f"https://x/{key}", "page_url": "p", "author": "a", "licence": "L",
                "words": {"ship"}, "title_words": {"ship"}, "width": w, "height": h}
    recs = [rec("a.jpg", 1200, 2000), rec("b.jpg", 2000, 1200), rec("c.jpg", 0, 0)]
    assert pick_image(recs, {"ship"}, set(), tmp_path, _client(), tall=False).path.name == "b.jpg"
    assert pick_image(recs, {"ship"}, set(), tmp_path, _client(), tall=True).path.name == "a.jpg"
    assert pick_image(recs[:1], {"ship"}, set(), tmp_path, _client(), tall=False).path.name == "a.jpg"


def test_pick_clip_skips_green_screen(tmp_path, monkeypatch):
    monkeypatch.setattr(footage, "is_green_screen", lambda path, seconds=0: path.name == "green.mp4")
    cands = [_cand("green.mp4", 1920, 1080), _cand("fine.mp4", 1920, 1080)]
    assert pick_clip(cands, {"ship"}, set(), tmp_path, _client()).path.name == "fine.mp4"
    assert pick_clip(cands[:1], {"ship"}, set(), tmp_path, _client()) is None


def _make(path, colour):
    subprocess.run([ffmpeg_exe(), "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={colour}:s=160x90:d=3:r=10",
                    "-pix_fmt", "yuv420p", str(path)], check=True)


def test_is_green_screen_on_real_clips(tmp_path):
    _make(tmp_path / "g.mp4", "0x00ff00")
    _make(tmp_path / "r.mp4", "0x884422")
    assert is_green_screen(tmp_path / "g.mp4", 3.0)
    assert not is_green_screen(tmp_path / "r.mp4", 3.0)


def test_footage_passes_tall_only_to_finders_that_take_it(tmp_path):
    seen = []

    def new_style(query, words, used, tall=None):
        seen.append(tall)
        return None

    old_calls = []
    _Footage(new_style, vertical=True)._new("ship", {"ship"})
    _Footage(lambda q, w, u: old_calls.append(1))._new("ship", {"ship"})
    assert seen == [True] and old_calls == [1]


def test_reuse_tie_goes_to_matching_shape(tmp_path):
    from PIL import Image
    Image.new("RGB", (100, 200)).save(tmp_path / "tall.jpg")
    Image.new("RGB", (200, 100)).save(tmp_path / "wide.jpg")
    tall = Clip(tmp_path / "tall.jpg", "p", "a", 1e9, frozenset({"ship", "sea"}))
    wide = Clip(tmp_path / "wide.jpg", "p", "a", 1e9, frozenset({"ship", "sea"}))
    f = _Footage(lambda *a: None, vertical=True)  # only the reels prefer the matching shape
    assert f._reuse({"ship", "sea"}, 3.0, set(), [wide, tall])[0].path.name == "tall.jpg"
    long = _Footage(lambda *a: None, vertical=False)  # the long video has no shape preference: a tie keeps the list order
    assert long._reuse({"ship", "sea"}, 3.0, set(), [tall, wide])[0].path.name == "tall.jpg"
    assert long._reuse({"ship", "sea"}, 3.0, set(), [wide, tall])[0].path.name == "wide.jpg"


def test_a_clip_that_fades_in_from_black_is_dark(tmp_path):
    """Run 50977551510: every black gap was a dark stock clip (space clips fade in through black)."""
    from autopilot.footage import is_dark_clip
    fade = tmp_path / "fade.mp4"
    subprocess.run([ffmpeg_exe(), "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=160x90:d=6:r=10,fade=t=in:st=0:d=2",
                    "-pix_fmt", "yuv420p", str(fade)], check=True)
    _make(tmp_path / "r.mp4", "0x884422")
    assert is_dark_clip(fade, 6.0)
    assert not is_dark_clip(tmp_path / "r.mp4", 3.0)
    assert not is_dark_clip(tmp_path / "missing.mp4", 3.0)  # unreadable is not called dark
