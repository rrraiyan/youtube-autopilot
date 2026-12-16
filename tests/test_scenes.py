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


# ---------- nothing cut off, nothing in the caption band ----------

LONG = "The very long label that must be wrapped shrunk and never cut off at either edge of the frame"
SIZES = [(1920, 1080), (1080, 1920)]
LONG_BEATS = {
    "compare_bars": {"type": "compare_bars", "title": LONG + " " + LONG, "unit": "years", "source": "Src",
                     "items": [{"label": LONG, "value": 2000, "quote": "q"}, {"label": "Short", "value": 1234.5, "quote": "q"},
                               {"label": "Mid", "value": 80, "quote": "q"}]},
    "counter": {"type": "counter", "title": LONG, "value": 2300000, "unit": LONG, "quote": "q"},
    "timeline": {"type": "timeline", "title": LONG, "events": [
        {"label": "First underwater concrete in Baiae " + LONG, "year": "37 BC", "quote": "q"},
        {"label": "Middle", "year": "79 AD", "quote": "q"},
        {"label": "Pantheon dedicated in Rome " + LONG, "year": "126 AD", "quote": "q"}]},
    "process": {"type": "process", "title": LONG, "steps": [{"label": LONG, "quote": "q"} for _ in range(6)]},
    "map_route": {"type": "map_route", "title": LONG, "points": [
        {"label": "Start " + LONG, "lat": 31.2, "lon": 29.9, "quote": "q"},
        {"label": "Middle " + LONG, "lat": 38.0, "lon": 20.0, "quote": "q"},
        {"label": "End " + LONG, "lat": 41.9, "lon": 12.5, "quote": "q"}]},
}


def last_frame(beat, size):
    """The scene's last frame drawn on a flat grey background, and a mask of the pixels that differ from it."""
    import numpy as np
    from PIL import ImageDraw
    w, h = size
    seconds, u = scenes.duration(beat), min(size) / 1080
    frames = []
    for grey in (40,):
        img = Image.new("RGB", size, (grey, grey, grey))
        draw = ImageDraw.Draw(img)
        scenes._title(draw, beat, size, seconds, u)
        if beat["type"] == "map_route":
            scenes._map_route(draw, img, beat, size, seconds, seconds, u, {})
        else:
            scenes.DRAWERS[beat["type"]](draw, img, beat, size, seconds, seconds, u)
        frames.append(np.asarray(img).astype(int))
    return frames[0], np.full((h, w, 3), 40)


@pytest.mark.parametrize("kind", ["compare_bars", "counter", "timeline", "process"])
@pytest.mark.parametrize("size", SIZES)
def test_long_text_stays_inside_the_frame_and_above_the_caption_band(kind, size):
    import numpy as np
    w, h = size
    a, b = last_frame(LONG_BEATS[kind], size)
    drawn = np.abs(a - b).sum(axis=2) > 30  # pixels that do not just show the background
    band = 0.78 if h > w else 0.80
    assert drawn.any()
    assert not drawn[round(h * band):].any(), "something is drawn in the caption band"
    ys, xs = np.nonzero(drawn)
    assert xs.min() >= 0.02 * w and xs.max() <= 0.98 * w and ys.min() >= 0


@pytest.mark.parametrize("size", SIZES)
def test_map_stays_inside_its_panel_and_above_the_caption_band(size):
    import numpy as np
    w, h = size
    a, b = last_frame(LONG_BEATS["map_route"], size)
    drawn = np.abs(a - b).sum(axis=2) > 30
    assert not drawn[round(h * (0.78 if h > w else 0.80)):].any()
    ys, xs = np.nonzero(drawn)
    assert xs.min() >= 0.045 * w and xs.max() <= 0.955 * w


def test_fit_wraps_shrinks_and_ends_with_an_ellipsis_only_as_a_last_resort():
    lines, size = scenes._fit("Distance from Pompeii to Privernum site with matching walls", 60, 900, 2)
    assert " ".join(lines) == "Distance from Pompeii to Privernum site with matching walls" and len(lines) <= 2 and 33 <= size <= 60
    assert all(scenes._font(size).getlength(x) <= 900 for x in lines)
    lines, size = scenes._fit(LONG * 3, 60, 500, 2)
    assert size == 33 and len(lines) == 2 and lines[-1].endswith("\u2026")
    assert scenes._font(size).getlength(lines[-1]) <= 500


def test_bar_value_label_never_passes_the_right_edge():
    import numpy as np
    for size in SIZES:
        w = size[0]
        a, b = last_frame({**LONG_BEATS["compare_bars"], "unit": "kilometres of aqueduct per year"}, size)
        xs = np.nonzero((np.abs(a - b).sum(axis=2) > 30).any(axis=0))[0]
        assert xs.max() <= 0.97 * w


@pytest.mark.parametrize("unit,items", [
    ("years / percent", [{"label": "A", "value": 1}, {"label": "B", "value": 2}]),
    ("years or percent", [{"label": "A", "value": 1}, {"label": "B", "value": 2}]),
    ("m", [{"label": "A", "value": 1, "unit": "years"}, {"label": "B", "value": 2, "unit": "percent"}]),
])
def test_bars_with_mixed_units_are_rejected(unit, items, tmp_path, picture):
    beat = {"type": "compare_bars", "unit": unit, "items": items}
    with pytest.raises(ValueError, match="bars need one unit"):
        scenes._validate(beat)
    assert scenes.render(beat, picture, (320, 180), tmp_path / "b.mp4") == picture
    scenes._validate({"type": "compare_bars", "unit": "years", "items": [{"label": "A", "value": 1, "unit": "years"}, {"label": "B", "value": 2}]})
