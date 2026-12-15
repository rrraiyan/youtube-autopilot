"""Lane B motion rules: pan cap, push-in for short shots, depth movement scaled by length, no orbit under 4 s, crops, maps."""
import logging
import re
import wave

import cv2
import numpy as np
import pytest

from autopilot import motion, render
from test_render import _info

SIZE = (192, 108)


def _speeds(move, seconds):
    """Largest movement of any pixel from one frame to the next, as a share of the frame width per second, over a shot."""
    width, height = SIZE
    sw, sh = width // 4, height // 4
    grid = np.meshgrid((np.arange(sw, dtype=np.float32) + 0.5) * width / sw - 0.5, (np.arange(sh, dtype=np.float32) + 0.5) * height / sh - 0.5)
    strength = motion.move_strength(seconds)
    ramp = np.tile(np.linspace(0, 1, sw, dtype=np.float32), (sh, 1))  # near and far pixels both present
    n = max(1, round(seconds * motion.FPS))
    worst, last = 0.0, None
    for i in range(n):
        p = i / max(n - 1, 1)
        mx, my = motion._maps(ramp, move, p, i / motion.FPS, grid, SIZE, strength)
        if last is not None:
            step = max(np.abs(mx - last[0]).max(), np.abs(my - last[1]).max())
            worst = max(worst, step * motion.FPS / width)
        last = (mx, my)
    return worst


@pytest.mark.parametrize("seconds", [2.0, 3.0, 4.0, 8.0])
def test_no_frame_moves_faster_than_the_cap(seconds):
    moves = {motion.choose_move(prev, f"seed{i}", emphasis=i % 3 == 0, seconds=seconds)
             for i in range(60) for prev in (None, "dolly_in", "orbit", "truck_left")}
    assert moves  # every move that can be picked for this length
    for move in moves:
        assert _speeds(move, seconds) <= 0.03 * 1.05, (move, seconds)


def test_short_shots_only_push_in_and_no_orbit_under_four_seconds():
    for seconds in (1.0, 2.0, 2.4):
        assert {motion.choose_move(None, f"s{i}", emphasis=True, seconds=seconds) for i in range(40)} == {"dolly_in"}
        assert motion.choose_move("dolly_in", "s", seconds=seconds) == "dolly_out"  # never the same move twice running
    for seconds in (2.5, 3.9):
        assert "orbit" not in {motion.choose_move(None, f"s{i}", seconds=seconds) for i in range(200)}
    assert "orbit" in {motion.choose_move(None, f"s{i}", seconds=4.0) for i in range(200)}
    assert motion.PUNCH not in {motion.choose_move(None, f"s{i}", emphasis=True, seconds=6.0) for i in range(5)}


def test_depth_movement_scales_with_length():
    assert motion.move_strength(2.0) < motion.move_strength(4.0) < motion.move_strength(8.0) == 1.0
    assert motion.move_strength(30.0) == 1.0 and motion.move_strength(0.5) > 0


def test_moves_ease_in_and_out():
    for move in motion.MOVES:
        a, b = motion.camera(move, 0.0), motion.camera(move, 0.02)
        mid, end = motion.camera(move, 0.5), motion.camera(move, 1.0)
        assert max(abs(x - y) for x, y in zip(a, b)) < 0.01  # almost still at the start
        assert max(abs(x - y) for x, y in zip(motion.camera(move, 0.98), end)) < 0.01  # and at the end
        assert mid != a or mid != end


def test_cropped_shot_shows_the_crop_and_vertical_default_is_the_centre():
    img = np.zeros((200, 600, 3), np.uint8)
    img[:, :200] = (255, 0, 0)  # BGR: blue left, green middle, red right
    img[:, 200:400] = (0, 255, 0)
    img[:, 400:] = (0, 0, 255)
    flat = lambda bgr: np.full(bgr.shape[:2], 0.5, np.float32)
    mean = lambda crop: np.mean(next(motion.frames(img, 0.1, (90, 160), "dolly_in", depth_fn=flat, crop=crop)).reshape(-1, 3), axis=0)
    assert mean(None)[1] > 200 and mean(None)[0] < 60 and mean(None)[2] < 60  # centre: green
    assert mean((0.67, 0, 0.33, 1))[2] > 200  # right third: red
    assert mean((0, 0, 0.33, 1))[0] > 200  # left third: blue


def test_maps_never_get_depth_motion(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOPILOT_MOTION", "1")
    called = []
    monkeypatch.setattr(motion, "still_segment", lambda *a, **k: called.append(1))
    shot = render.Shot(0, 5, tmp_path / "a.png", kind="map")
    assert render._moving_still(shot, 0, (160, 288), 5.0, tmp_path / "m.mp4", None) is None and not called


def test_depth_failure_is_logged_with_the_exception(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("AUTOPILOT_MOTION", "1")

    def boom(*a, **k):
        raise RuntimeError("no cv2 here")

    monkeypatch.setattr(motion, "still_segment", boom)
    with caplog.at_level(logging.WARNING, logger="autopilot.render"):
        assert render._moving_still(render.Shot(0, 5, tmp_path / "a.png"), 0, (160, 288), 5.0, tmp_path / "m.mp4", None) is None
    assert any(r.levelno == logging.WARNING and "no cv2 here" in (r.exc_text or "") + str(r.exc_info[1]) for r in caplog.records)


def _reach(expr):
    return float(re.search(r"clip\(-?\d+\*([\d.]+)\*", expr).group(1))


def test_plain_zoom_pan_is_capped_and_absent_when_short_or_vertical():
    for seconds in (2.0, 4.0, 8.0):
        reach = _reach(render._still(0, 1920, 1080, seconds, 1))
        assert 3 * reach / seconds <= 0.03 * 1920 * 1.001  # smoothstep peaks at 1.5x its average speed
    assert _reach(render._still(0, 1920, 1080, 2.0, 1)) == 0 and _reach(render._still(0, 1080, 1920, 8.0, 1)) == 0
    assert "(1+" in render._still(0, 1920, 1080, 2.0, -1) and "1-min(" not in render._still(0, 1920, 1080, 2.0, -1)  # short shots push in
    assert "crop=w=iw*0.5000" in render._still(0, 1080, 1920, 4.0, 1, (0.25, 0.0, 0.5, 1.0))


def test_reel_with_crop_renders_at_vertical_size(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    photo = work / "p.png"
    cv2.imwrite(str(photo), np.random.default_rng(2).integers(0, 255, (900, 1600, 3), dtype=np.uint8))
    audio = work / "a.wav"
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\0\0" * 48000)
    out = work / "o.mp4"
    render.render_window(audio, 0, 2.0, [render.Shot(0, 2.0, photo, crop=(0.6, 0.1, 0.35, 0.8))], [], "", out, vertical=True)
    seconds, w, h = _info(out)
    assert (w, h) == (1080, 1920) and seconds == pytest.approx(2.0, abs=0.1)
