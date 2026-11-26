import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from autopilot import motion, render


def fake_depth(bgr):
    """Left half far, a near block in the middle: enough structure for parallax and a foreground."""
    h, w = bgr.shape[:2]
    d = np.tile(np.linspace(0.1, 0.4, w, dtype=np.float32), (h, 1))
    d[h // 4 : 3 * h // 4, w // 3 : 2 * w // 3] = 0.95
    return d


def picture(w=320, h=240):
    rng = np.random.default_rng(1)
    return rng.integers(0, 255, (h, w, 3), dtype=np.uint8)


def test_displacement_is_bounded_for_every_move():
    depth = fake_depth(picture(400, 300))
    for move in motion.MOVES:
        for p in np.linspace(0, 1, 11):
            dx, dy = motion.displacement_field(depth, move, float(p))
            assert np.abs(dx).max() <= motion.MAX_DISP * 400 + 1e-4
            assert np.abs(dy).max() <= motion.MAX_DISP * 400 + 1e-4


def test_frame_count_and_size():
    out = list(motion.frames(picture(), 0.5, (160, 288), "truck_left", depth_fn=fake_depth))
    assert len(out) == 15
    assert all(f.shape == (288, 160, 3) and f.dtype == np.uint8 for f in out)
    assert not np.array_equal(out[0], out[-1])  # it moves


def test_far_pixels_move_less_than_near_ones():
    depth = fake_depth(picture())
    dx, _ = motion.displacement_field(depth, "truck_right", 1.0)
    assert abs(dx[120, 160]) > abs(dx[120, 10])


def test_parallax_clip_writes_a_video(tmp_path):
    out = motion.parallax_clip(picture(), 0.4, (160, 288), "dolly_in", tmp_path / "a.mp4", depth_fn=fake_depth)
    cap = cv2.VideoCapture(str(out))
    assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == 12
    assert (int(cap.get(3)), int(cap.get(4))) == (160, 288)


def test_layered_clip_renders_and_foreground_moves_differently(tmp_path):
    frames = list(motion.frames(picture(), 1.0, (160, 288), "dolly_in", layered=True, depth_fn=fake_depth))
    assert len(frames) == 30
    plain = list(motion.frames(picture(), 1.0, (160, 288), "dolly_in", layered=False, depth_fn=fake_depth))
    assert not np.array_equal(frames[-1], plain[-1])


def test_mask_is_feathered_and_none_without_foreground():
    depth = fake_depth(picture(400, 300))
    mask = motion.foreground_mask(depth)
    assert mask is not None
    soft = (mask > 0.02) & (mask < 0.98)
    assert soft.sum() > 100  # an edge band, not a hard cut
    assert mask[150, 200] > 0.95 and mask[5, 5] < 0.05
    assert motion.foreground_mask(np.full((300, 400), 0.5, np.float32)) is None


def test_moves_vary_between_consecutive_shots():
    previous, seen = None, []
    for i in range(40):
        move = motion.choose_move(previous, f"s{i}")
        assert move != previous
        seen.append(move)
        previous = move
    assert len(set(seen)) >= 4
    assert motion.choose_move("dolly_in", 1, emphasis=True) == motion.PUNCH
    assert motion.choose_move(motion.PUNCH, 1, emphasis=True) != motion.PUNCH


def test_punch_in_scales_fast_then_holds():
    assert motion._punch(0) == pytest.approx(1.0)
    assert motion._punch(motion.PUNCH_SECONDS) == pytest.approx(motion.PUNCH_ZOOM)
    assert motion._punch(2.0) == pytest.approx(motion.PUNCH_ZOOM)


def test_character_descriptions_pick_layers():
    assert motion.is_character("a wooden mannequin in a navy coat standing at the door")
    assert not motion.is_character("a lighthouse on a rock at dusk")


def test_depth_map_is_cached_by_picture_hash(tmp_path):
    img = tmp_path / "p.png"
    cv2.imwrite(str(img), picture())
    calls = []

    def est(rgb):
        calls.append(1)
        return rgb[..., 0].astype(np.float32)

    a = motion.depth_map(img, tmp_path / "d", est)
    b = motion.depth_map(img, tmp_path / "d", est)
    assert len(calls) == 1 and a.shape == (240, 320) and 0 <= a.min() and a.max() <= 1
    assert np.allclose(a, b, atol=1e-3)


def test_transitions():
    a, b = np.zeros((90, 160, 3), np.uint8), np.full((90, 160, 3), 200, np.uint8)
    flash = motion.transition_frames(a, b, "flash")
    assert len(flash) == 3 and (flash[1] == 255).all()
    whip = motion.transition_frames(a, b, "whip", 6)
    assert len(whip) == 6 and all(f.shape == a.shape for f in whip)
    assert motion.transition_frames(a, b, "cut") == []
    assert "xfade" in motion.xfade_filter("zoom_through", 2.0)
    assert motion.xfade_filter("whip", 2.0) is None


def test_render_falls_back_to_plain_zoom_on_error(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOPILOT_MOTION", "1")

    def boom(*a, **k):
        raise RuntimeError("no depth model")

    monkeypatch.setattr(motion, "parallax_clip", boom)
    shot = render.Shot(0, 1, tmp_path / "a.jpg")
    assert render._moving_still(shot, 0, (160, 288), 1.0, tmp_path / "m.mp4", None) is None


def test_render_uses_motion_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOPILOT_MOTION", "1")
    img = tmp_path / "a.png"
    cv2.imwrite(str(img), picture())
    monkeypatch.setattr(motion, "depth_map", lambda image, *a, **k: fake_depth(cv2.imread(str(image))))
    shot = render.Shot(0, 1, img, description="a map of Egypt")
    assert render._moving_still(shot, 0, (160, 288), 1.0, tmp_path / "m.mp4", None) is None  # maps keep the plain pan
    shot = render.Shot(0, 1, img)
    out, move = render._moving_still(shot, 0, (160, 288), 0.5, tmp_path / "m.mp4", None)
    assert out.exists() and move in (*motion.MOVES, motion.PUNCH)
