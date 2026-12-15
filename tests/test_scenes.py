import subprocess

import pytest
from PIL import Image

from autopilot import scenes
from autopilot.checks import ffmpeg_exe

BEATS = {
    "compare_bars": {"type": "compare_bars", "title": "Heights", "unit": "m", "source": "Src",
                     "items": [{"label": "A", "value": 146.6, "quote": "q"}, {"label": "B", "value": 65, "quote": "q"}]},
    "counter": {"type": "counter", "title": "Blocks", "value": 2300000, "unit": "blocks", "source": "Src", "quote": "q"},
    "timeline": {"type": "timeline", "events": [{"label": "One", "year": "753 BC", "quote": "q"},
                                                {"label": "Two", "year": "476 AD", "quote": "q"}]},
    "process": {"type": "process", "steps": [{"label": "Mix", "quote": "q"}, {"label": "Pour", "quote": "q"},
                                             {"label": "Set", "quote": "q"}]},
    "map_route": {"type": "map_route", "points": [{"label": "A", "lat": 31.2, "lon": 29.9, "quote": "q"},
                                                  {"label": "B", "lat": 41.9, "lon": 12.5, "quote": "q"}]},
}


def probe(path):
    """Duration in seconds and the frame size, read from ffmpeg's own report (no ffprobe binary is shipped)."""
    r = subprocess.run([ffmpeg_exe(), "-i", str(path), "-f", "null", "-"], capture_output=True, text=True)
    import re
    d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r.stderr)
    s = re.search(r"Video: h264.*?, (\d+)x(\d+)", r.stderr)
    assert d and s, r.stderr[-300:]
    return int(d[1]) * 3600 + int(d[2]) * 60 + float(d[3]), (int(s[1]), int(s[2]))


@pytest.fixture
def picture(tmp_path):
    p = tmp_path / "bg.jpg"
    Image.new("RGB", (400, 300), (120, 90, 60)).save(p)
    return p


@pytest.mark.parametrize("kind", list(BEATS))
@pytest.mark.parametrize("size", [(320, 180), (180, 320)])
def test_each_scene_renders_a_valid_clip(kind, size, tmp_path, picture):
    out = scenes.render(BEATS[kind], picture, size, tmp_path / f"{kind}.mp4")
    seconds, found = probe(out)
    assert found == size
    assert 3 <= seconds <= 6.2
    assert abs(seconds - scenes.duration(BEATS[kind])) < 0.1


def test_missing_background_uses_a_gradient(tmp_path):
    out = scenes.render(BEATS["counter"], None, (320, 180), tmp_path / "c.mp4")
    assert probe(out)[1] == (320, 180)


def test_unreadable_background_uses_a_gradient(tmp_path):
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not a picture")
    assert probe(scenes.render(BEATS["counter"], bad, (320, 180), tmp_path / "c.mp4"))[1] == (320, 180)


def test_bad_beat_gives_back_the_background(tmp_path, picture):
    assert scenes.render({"type": "timeline", "events": []}, picture, (320, 180), tmp_path / "t.mp4") == picture
    with pytest.raises(ValueError):
        scenes.render({"type": "timeline", "events": []}, None, (320, 180), tmp_path / "t.mp4")


def test_scenes_draw_something(tmp_path):
    """The clip differs from the bare background clip: the overlay is really drawn."""
    import numpy as np
    bg = scenes._background(None, (320, 180))
    frame = scenes._base_frame(bg, (320, 180), 0.0, 4.0, 1).copy()
    img = Image.fromarray(frame)
    from PIL import ImageDraw
    scenes._bars(ImageDraw.Draw(img), img, BEATS["compare_bars"], (320, 180), 3.0, 4.0, 180 / 1080)
    assert np.abs(np.asarray(img).astype(int) - frame).sum() > 0


def test_map_point_with_text_coordinates_falls_back_to_the_background(tmp_path):
    from autopilot import scenes
    bg = tmp_path / "bg.jpg"
    from PIL import Image
    Image.new("RGB", (64, 36), (90, 90, 90)).save(bg)
    beat = {"type": "map_route", "points": [{"label": "A", "lat": "31.2 N", "lon": 29.9, "quote": "q"}, {"label": "B", "quote": "q"}]}
    assert scenes.render(beat, bg, (320, 180), tmp_path / "out.mp4") == bg
