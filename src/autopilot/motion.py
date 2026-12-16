"""Make still pictures move: depth parallax, a separately moving foreground layer, camera moves, transitions.

A depth map (Depth-Anything-V2-Small, Apache-2.0, on CPU) says how near each pixel is. Every frame moves
near pixels more than far ones (cv2.remap), so a flat picture seems to have a camera moving through it.
For a picture of a character the nearest layer is cut out and moves on its own (breathing, a slight sway,
a small step toward the camera) over a parallax background with the hole behind it filled in.
Nothing here may fail a render: the caller falls back to the plain zoom on any error.
"""
import hashlib
import math
import os
import random
import re
import subprocess
from pathlib import Path

import cv2
import numpy as np

from autopilot.checks import ffmpeg_exe

FPS = 30
MODEL = "depth-anything/Depth-Anything-V2-Small-hf"  # Apache-2.0; the Base and Large sizes are non-commercial
DEPTH_DIR = Path("cache") / "depth"
MAX_DISP = 0.03  # the largest sideways shift of any pixel, as a share of the frame width
BASE_ZOOM = 1.07  # every frame is scaled up a little so moving edges stay inside the picture
DEPTH_MID = 0.45  # depth that stays put when the camera moves (0 far, 1 near)
DOLLY = 0.06  # extra scale of the nearest pixels at the end of a dolly
MOVES = ("dolly_in", "dolly_out", "truck_left", "truck_right", "pedestal_up", "orbit")
MIN_MOVE_SECONDS = 2.5  # a shot shorter than this only pushes in or pulls out, alternating
MIN_ORBIT_SECONDS = 4.0
FULL_MOVE_SECONDS = 8.0  # depth movement is scaled by length / this, up to 1; so a short shot moves less, not faster
MAX_PAN = 0.03  # no pixel may move faster than this share of the frame width per second
PUNCH = "punch_in"
PUNCH_ZOOM, PUNCH_SECONDS = 1.08, 0.3
CHARACTER_WORDS = re.compile(
    r"\b(man|woman|boy|girl|person|people|character|figure|mannequin|child|kid|elias|tom|he|she|"
    r"walking|standing|sitting|wearing)\b", re.I)


def enabled() -> bool:
    return os.environ.get("AUTOPILOT_MOTION", "1") != "0"


FLAT_DEPTH = 0.725  # the one depth every pixel gets in a flat move: a uniform slow pan of half MAX_DISP and a gentle zoom


def depth_on() -> bool:
    """Depth parallax only when AUTOPILOT_DEPTH=1. 16 Dec: the owner saw the depth warp bend still pictures ("breaks the
    picture"), so by default a still gets a flat move: the whole picture zooms and pans together, nothing is warped."""
    return os.environ.get("AUTOPILOT_DEPTH", "0") == "1"


# ---------- depth ----------

_state: dict = {"pipe": None}


def _estimate(rgb: np.ndarray) -> np.ndarray:
    """Relative depth of an RGB picture, any scale; larger is nearer. The model loads once per process."""
    if _state["pipe"] is None:
        from transformers import pipeline  # slow import, only needed here
        _state["pipe"] = pipeline("depth-estimation", model=MODEL, device="cpu")
    from PIL import Image
    out = _state["pipe"](Image.fromarray(rgb))["predicted_depth"]
    return np.asarray(out.squeeze().cpu() if hasattr(out, "cpu") else out, dtype=np.float32)


def depth_map(image: "Path | np.ndarray", cache_dir: Path | None = None, estimator=None) -> np.ndarray:
    """Depth of a picture (a file or a BGR array) as float32 in 0..1 (1 nearest), the size of the picture.

    Cached under cache/depth/ by a hash of the picture's bytes.
    """
    if isinstance(image, np.ndarray):
        bgr, digest = image, hashlib.sha1(image.tobytes()).hexdigest()
    else:
        data = Path(image).read_bytes()
        digest = hashlib.sha1(data).hexdigest()
        bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"cannot read picture {image}")
    cache = (cache_dir or DEPTH_DIR) / f"{digest}.npy"
    if cache.exists():
        return np.load(cache).astype(np.float32)
    raw = (estimator or _estimate)(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    raw = cv2.resize(np.asarray(raw, np.float32), (bgr.shape[1], bgr.shape[0]), interpolation=cv2.INTER_CUBIC)
    lo, hi = np.percentile(raw, [1, 99])
    depth = np.clip((raw - lo) / max(hi - lo, 1e-6), 0, 1).astype(np.float32)
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.save(cache, depth.astype(np.float16))
    return depth


# ---------- canvas: picture fitted to the frame ----------

def _cover(a: np.ndarray, width: int, height: int, cx: float = 0.5) -> np.ndarray:
    """Scale to fill width x height, cropping the overflow around horizontal centre cx (0..1)."""
    h, w = a.shape[:2]
    s = max(width / w, height / h)
    a = cv2.resize(a, (max(width, round(w * s)), max(height, round(h * s))), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    x = int(np.clip(cx * a.shape[1] - width / 2, 0, a.shape[1] - width))
    y = (a.shape[0] - height) // 2
    return a[y:y + height, x:x + width]


def crop_box(bgr: np.ndarray, crop: tuple[float, float, float, float] | None) -> np.ndarray:
    """The part of the picture inside crop (x, y, width, height as fractions); all of it for None or a box that is empty."""
    if not crop:
        return bgr
    h, w = bgr.shape[:2]
    x0, y0 = int(np.clip(crop[0], 0, 1) * w), int(np.clip(crop[1], 0, 1) * h)
    x1, y1 = int(np.clip(crop[0] + crop[2], 0, 1) * w), int(np.clip(crop[1] + crop[3], 0, 1) * h)
    return bgr[y0:y1, x0:x1] if x1 - x0 >= 16 and y1 - y0 >= 16 else bgr


def fit_canvas(bgr: np.ndarray, depth: np.ndarray, width: int, height: int, centre: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """The picture and its depth at exactly width x height.

    A picture that fits the frame is cropped to fill it, centred on what is nearest. A picture that would lose
    too much sits whole on a blurred copy of itself, like the plain zoom does.
    """
    h, w = bgr.shape[:2]
    s = max(width / w, height / h)
    lost = 1 - min(width / (w * s), height / (h * s))
    near = depth ** 3
    cx = 0.5 if centre else float((near.sum(0) * np.arange(w)).sum() / max(near.sum(), 1e-6) / w)
    if lost <= 0.45:
        return _cover(bgr, width, height, cx), _cover(depth, width, height, cx)
    img = _cover(bgr, width, height, cx)
    bg = cv2.GaussianBlur(cv2.resize(img, (width // 8, height // 8), interpolation=cv2.INTER_AREA), (0, 0), 3)
    canvas = cv2.resize(bg, (width, height), interpolation=cv2.INTER_LINEAR)
    dcanvas = cv2.GaussianBlur(_cover(depth, width, height, cx), (0, 0), 25)
    f = min(width / w, height / h)
    fw, fh = round(w * f), round(h * f)
    x, y = (width - fw) // 2, (height - fh) // 2
    canvas[y:y + fh, x:x + fw] = cv2.resize(bgr, (fw, fh), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
    dcanvas[y:y + fh, x:x + fw] = cv2.resize(depth, (fw, fh), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
    return canvas, dcanvas


# ---------- camera ----------

def move_strength(seconds: float) -> float:
    """How much of a move's full depth movement a shot of this length gets (0.25..1). Longer shots move further,
    shorter ones less, so the speed stays about the same and under MAX_PAN."""
    return min(1.0, max(0.25, seconds / FULL_MOVE_SECONDS))


def _smooth(p: float) -> float:
    p = min(max(p, 0.0), 1.0)
    return p * p * (3 - 2 * p)


def camera(move: str, p: float) -> tuple[float, float, float, float]:
    """(tx, ty, dolly, zoom) at progress p of 0..1 for a move.

    tx, ty are sideways/up-down camera offsets in -1..1 (scaled by depth later), dolly is the extra scale
    of the nearest pixels, zoom is a scale of the whole picture (punch-in).
    """
    e = _smooth(p)
    t = 2 * e - 1
    if move == "dolly_in":
        return 0.0, 0.0, DOLLY * e, 1.0
    if move == "dolly_out":
        return 0.0, 0.0, DOLLY * (1 - e), 1.0
    if move == "truck_left":
        return -t, 0.0, 0.0, 1.0
    if move == "truck_right":
        return t, 0.0, 0.0, 1.0
    if move == "pedestal_up":
        return 0.0, -t, 0.0, 1.0
    if move == "orbit":
        a = t * math.pi / 3
        return math.sin(a) / math.sin(math.pi / 3), 0.3 * (1 - math.cos(a)) / (1 - math.cos(math.pi / 3)) - 0.15, DOLLY * 0.4 * e, 1.0
    if move == PUNCH:
        return 0.0, 0.0, DOLLY * 0.3 * p, 1.0  # the pop itself is `zoom`, set by the caller from the time
    raise ValueError(f"unknown move {move}")


def _punch(seconds_in: float) -> float:
    q = min(seconds_in / PUNCH_SECONDS, 1.0)
    return 1 + (PUNCH_ZOOM - 1) * (1 - (1 - q) ** 3)  # fast start, settles


def displacement_field(depth: np.ndarray, move: str, p: float, width: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Sideways and up-down shift in pixels of every pixel for a camera offset; never beyond MAX_DISP * width."""
    width = width or depth.shape[1]
    tx, ty, _, _ = camera(move, p)
    rel = (depth - DEPTH_MID) / 0.55  # -0.82..1 at most
    rel = np.clip(rel, -1, 1)
    return (tx * MAX_DISP * width * rel).astype(np.float32), (ty * MAX_DISP * width * rel).astype(np.float32)


def _maps(depth: np.ndarray, move: str, p: float, seconds_in: float, grid: tuple[np.ndarray, np.ndarray], size: tuple[int, int], strength: float = 1.0):
    """Remap tables for one frame. `depth` and `grid` are at reduced size (the shift is smooth, so it is
    computed small and scaled up: 10x faster); size is the frame (width, height)."""
    width, height = size
    gx, gy = grid
    _, _, dolly, _ = camera(move, p)
    dx, dy = displacement_field(depth, move, p, width)
    dx, dy = dx * strength, dy * strength
    zoom = BASE_ZOOM * (_punch(seconds_in) if move == PUNCH else 1.0) * (1 + dolly * strength * (0.35 + 0.65 * depth))
    cx, cy = (width - 1) / 2, (height - 1) / 2
    mx = cx + (gx - cx) / zoom + dx
    my = cy + (gy - cy) / zoom + dy
    return (cv2.resize(mx, size, interpolation=cv2.INTER_LINEAR), cv2.resize(my, size, interpolation=cv2.INTER_LINEAR))


# ---------- foreground layer ----------

def foreground_mask(depth: np.ndarray, feather: float = 3.0) -> np.ndarray | None:
    """Soft 0..1 mask of the nearest object, or None when there is no clear foreground (then plain parallax)."""
    blur = cv2.GaussianBlur(depth, (0, 0), 2)
    # near compared with what the same row shows elsewhere: the floor and the sky drop out, a figure stays
    rows = np.percentile(blur, 20, axis=1, keepdims=True)
    hard = ((blur - rows > 0.2) & (blur > 0.4)).astype(np.uint8)
    k = max(3, round(depth.shape[1] / 26) | 1)  # an opening wide enough to cut thin rails and poles off the figure
    hard = cv2.morphologyEx(hard, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    k = max(3, round(depth.shape[1] / 150) | 1)
    hard = cv2.morphologyEx(hard, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(hard)
    if n < 2:
        return None
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    hard = (labels == biggest).astype(np.uint8)
    share = hard.mean()
    if not 0.02 <= share <= 0.55:
        return None
    hard = cv2.erode(hard, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))  # keeps the old background colour out
    mask = cv2.GaussianBlur(hard.astype(np.float32), (0, 0), feather)
    return np.clip(mask, 0, 1)


def _plate(bgr: np.ndarray, depth: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Background with the foreground painted out (a quarter-size inpaint), and its depth with the hole filled."""
    height, width = depth.shape
    hole = cv2.dilate((mask > 0.02).astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))
    hole[int(np.nonzero(mask > 0.5)[0].max()) - 4:] = 0  # nothing moves below the feet, so no blurry fill there
    q = (width // 4, height // 4)
    small_hole = cv2.resize(hole, q, interpolation=cv2.INTER_NEAREST)
    small = cv2.inpaint(cv2.resize(bgr, q, interpolation=cv2.INTER_AREA), small_hole, 5, cv2.INPAINT_TELEA)
    small_d = cv2.inpaint((cv2.resize(depth, q, interpolation=cv2.INTER_AREA) * 255).astype(np.uint8), small_hole, 5, cv2.INPAINT_TELEA)
    fill = cv2.resize(small, (width, height), interpolation=cv2.INTER_CUBIC)
    fill_d = cv2.resize(small_d, (width, height), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
    a = cv2.GaussianBlur(hole.astype(np.float32), (0, 0), 4)[..., None]
    return (bgr * (1 - a) + fill * a).astype(np.uint8), (depth * (1 - a[..., 0]) + fill_d * a[..., 0]).astype(np.float32)


def _fg_matrix(pivot: tuple[float, float], p: float, t: float) -> np.ndarray:
    """The foreground's own motion (2x3): breathing, a slight sway and a small step toward the camera, all about
    the feet, so the layer stays joined to the background where it ends."""
    breathe = 1 + 0.012 * math.sin(2 * math.pi * t / 2.6)
    step = 1 + 0.03 * _smooth(p)
    angle = 1.0 * math.sin(2 * math.pi * t / 3.4)
    return cv2.getRotationMatrix2D(pivot, angle, breathe * step)


def is_character(description: str) -> bool:
    return bool(CHARACTER_WORDS.search(description or ""))


# ---------- moves ----------

def choose_move(previous: str | None, seed: "int | str" = 0, emphasis: bool = False, seconds: float | None = None) -> str:
    """A move that differs from the previous shot's. emphasis asks for the fast punch-in.

    With `seconds` (the shot's length): under MIN_MOVE_SECONDS only a slow push-in or pull-out, never the previous one; no orbit under MIN_ORBIT_SECONDS;
    no punch-in (it is faster than MAX_PAN) unless the length is not given.
    """
    rng = random.Random(str(seed))
    if seconds is not None and seconds < MIN_MOVE_SECONDS:
        return "dolly_out" if previous == "dolly_in" else "dolly_in"
    if emphasis and previous != PUNCH and seconds is None:
        return PUNCH
    options = [m for m in MOVES if m != previous and not (m == "orbit" and seconds is not None and seconds < MIN_ORBIT_SECONDS)]
    return rng.choice(options)


# ---------- rendering ----------

def _open_ffmpeg(out_path: Path, width: int, height: int) -> subprocess.Popen:
    return subprocess.Popen(
        [ffmpeg_exe(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
         "-s", f"{width}x{height}", "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "17", "-pix_fmt", "yuv420p", "-r", str(FPS), str(out_path)],
        stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )


def frames(image: "Path | np.ndarray", seconds: float, size: tuple[int, int], move: str, layered: bool = False,
           depth_fn=None, crop: tuple[float, float, float, float] | None = None):
    """Yield the frames (BGR arrays of `size` = (width, height)) of a still moving; int(seconds*30) of them, at least 1."""
    width, height = size
    if isinstance(image, np.ndarray):
        bgr = image
    else:
        bgr = cv2.imdecode(np.frombuffer(Path(image).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"cannot read picture {image}")
    if crop:
        bgr = crop_box(bgr, crop)
    # a cropped picture, or a file still whole, is looked up by what it holds; a vertical frame without a crop shows the centre
    if depth_fn is None and not depth_on():
        depth, layered = np.full(bgr.shape[:2], FLAT_DEPTH, np.float32), False  # flat: no depth model, no cut-out layer
    else:
        depth = (depth_fn or depth_map)(image if depth_fn is None and not crop else bgr)
    canvas, dep = fit_canvas(bgr, depth, width, height, centre=height > width)
    dep = cv2.GaussianBlur(dep, (0, 0), 1.5)  # a soft depth keeps edges from tearing
    mask = foreground_mask(dep) if layered else None
    if mask is not None:
        plate, plate_depth = _plate(canvas, dep, mask)
        fg = np.dstack([(canvas * mask[..., None]).astype(np.uint8), (mask * 255).astype(np.uint8)])  # premultiplied BGRA
        ys, xs = np.nonzero(mask > 0.5)
        pivot = (float((xs.mean() - (width - 1) / 2) * BASE_ZOOM + (width - 1) / 2), float((ys.max() - (height - 1) / 2) * BASE_ZOOM + (height - 1) / 2))
        small_dep = cv2.resize(dep, (max(width // 4, 2), max(height // 4, 2)), interpolation=cv2.INTER_AREA)
    else:
        plate, plate_depth = canvas, dep
    sw, sh = max(width // 4, 2), max(height // 4, 2)
    small_depth = cv2.resize(plate_depth, (sw, sh), interpolation=cv2.INTER_AREA)
    grid = np.meshgrid((np.arange(sw, dtype=np.float32) + 0.5) * width / sw - 0.5, (np.arange(sh, dtype=np.float32) + 0.5) * height / sh - 0.5)
    strength = (0.6 if mask is not None else 1.0) * move_strength(seconds)  # less parallax when a layer is cut out; less on short shots
    n = max(1, round(seconds * FPS))
    for i in range(n):
        p = i / max(n - 1, 1)
        t = i / FPS
        mx, my = _maps(small_depth, move, p, t, grid, (width, height), strength)
        frame = cv2.remap(plate, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        if mask is not None:  # same camera as the background (so the seam at the feet matches), then its own motion
            fx, fy = _maps(small_dep, move, p, t, grid, (width, height), strength)
            layer = cv2.remap(fg, fx, fy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
            layer = cv2.warpAffine(layer, _fg_matrix(pivot, p, t), (width, height), flags=cv2.INTER_LINEAR)
            a = layer[..., 3:4].astype(np.float32) / 255
            frame = np.clip(layer[..., :3] + frame * (1 - a), 0, 255).astype(np.uint8)
        yield frame


def parallax_clip(image: "Path | np.ndarray", seconds: float, size: tuple[int, int], move: str, out_path: Path,
                  layered: bool = False, depth_fn=None, crop=None) -> Path:
    """Render a still as a moving clip (libx264, yuv420p, 30 fps) of `seconds` at `size` (width, height)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    proc = _open_ffmpeg(out_path, *size)
    try:
        for frame in frames(image, seconds, size, move, layered, depth_fn, crop):
            proc.stdin.write(np.ascontiguousarray(frame).tobytes())
        proc.stdin.close()
    except BaseException:
        proc.kill()
        raise
    finally:
        proc.wait()
    if proc.returncode != 0 or not out_path.exists():
        raise RuntimeError("ffmpeg failed while writing a moving still")
    return out_path


def still_segment(image: Path, seconds: float, size: tuple[int, int], out_path: Path, previous: str | None,
                  index: int = 0, description: str = "",
                  crop: tuple[float, float, float, float] | None = None) -> tuple[Path, str]:
    """The renderer's one call: a moving clip for a still plus the move used (pass it back as `previous`)."""
    emphasis = seconds >= 1.0 and random.Random(f"{image.name}{index}").random() < 0.15
    move = choose_move(previous, f"{image.name}{index}", emphasis, seconds)
    layered = is_character(description)
    return parallax_clip(image, seconds, size, move, out_path, layered=layered, crop=crop), move


# ---------- transitions ----------

TRANSITIONS = ("cut", "zoom_through", "whip", "flash")
XFADE = {"zoom_through": ("zoomin", 0.3)}  # FFmpeg xfade name and length in seconds


def xfade_filter(kind: str, offset: float) -> str | None:
    """The xfade filter text joining [0:v] and [1:v] for a transition starting `offset` s into the first clip, else None."""
    if kind not in XFADE:
        return None
    name, length = XFADE[kind]
    return f"xfade=transition={name}:duration={length}:offset={offset:.3f}"


def _motion_blur(frame: np.ndarray, length: int) -> np.ndarray:
    if length < 2:
        return frame
    kernel = np.zeros((length, length), np.float32)
    kernel[length // 2, :] = 1 / length
    return cv2.filter2D(frame, -1, kernel, borderType=cv2.BORDER_REPLICATE)


def transition_frames(a_last: np.ndarray, b_first: np.ndarray, kind: str, count: int = 6) -> list[np.ndarray]:
    """Frames that replace the cut between two shots: `whip` (a motion-blurred fast pan) or `flash` (3 white frames).

    Built from the last frame of the first shot and the first frame of the second.
    """
    height, width = a_last.shape[:2]
    if kind == "flash":
        white = np.full_like(a_last, 255)
        return [cv2.addWeighted(a_last, 0.4, white, 0.6, 0), white, cv2.addWeighted(b_first, 0.4, white, 0.6, 0)]
    if kind != "whip":
        return []
    out = []
    strip = np.concatenate([a_last, b_first], axis=1)  # one wide picture panned across, so shot A whips out and B in
    for i in range(count):
        e = _smooth((i + 1) / (count + 1))
        x = int(round(e * width))
        view = strip[:, x:x + width]
        blur = int(1 + 2 * round(width * 0.08 * math.sin(math.pi * (i + 1) / (count + 1)) / 2))
        out.append(_motion_blur(view, blur))
    return out
