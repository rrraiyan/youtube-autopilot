"""Data scenes: one short clip per data beat (models.BEAT_TYPES), drawn over a darkened, slowly moving background picture.

Frames are drawn with Pillow and piped to ffmpeg, so a scene costs a few seconds of CPU and nothing else.
A beat is a dict with a "type", an optional "title" and "source" (the source line shown small at the bottom), and:
- compare_bars: "items": [{"label", "value", "quote"}], optional "unit"
- counter:      "value", optional "unit" and "quote"
- timeline:     "events": [{"label", "year", "quote"}]
- process:      "steps": [{"label", "quote"}]
- map_route:    "points": [{"label", "lat", "lon", "quote"}]  (lat/lon missing on any point: points are spaced evenly)
The quotes are kept in the script as evidence; only the source line is drawn.
"""
import json
import math
import subprocess
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from autopilot.checks import ffmpeg_exe

FPS = 30
DARKEN = 0.38  # share of the picture's brightness that is kept
DRIFT = 1.10  # the background is drawn 10% larger and slides inside that margin
WHITE, GOLD, STEEL, GREY, NAVY = (255, 255, 255), (240, 176, 56), (92, 148, 206), (176, 184, 192), (14, 24, 40)
LAND_FILE = Path(__file__).resolve().parents[2] / "cache" / "natural_earth_50m_countries.geojson"
FONT_FILES = (
    Path("C:/Windows/Fonts/arialbd.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
)


# ---------- easing and drawing helpers ----------

def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def out_cubic(x: float) -> float:
    return 1 - (1 - _clamp(x)) ** 3


def out_expo(x: float) -> float:
    x = _clamp(x)
    return 1.0 if x >= 1 else 1 - 2 ** (-10 * x)


def out_back(x: float) -> float:
    x = _clamp(x)
    c = 1.70158
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def _window(t: float, start: float, length: float) -> float:
    """0 before `start`, 1 after start+length, linear between."""
    return _clamp((t - start) / length) if length > 0 else float(t >= start)


@lru_cache(maxsize=64)
def _font(size: int):
    size = max(8, int(size))
    for f in FONT_FILES:
        if f.exists():
            try:
                return ImageFont.truetype(str(f), size)
            except OSError:
                pass
    return ImageFont.load_default(size=size)


@lru_cache(maxsize=2048)
def _sprite(text: str, size: int, fill: tuple) -> tuple:
    """The text drawn once on a transparent layer: (layer, pad, width, ascent, descent). Drawing glyphs is the slow part of a frame."""
    font = _font(size)
    stroke = max(1, size // 14)
    pad = stroke + 2
    ascent, descent = font.getmetrics()
    width = math.ceil(font.getlength(text))
    layer = Image.new("RGBA", (width + 2 * pad, ascent + descent + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(layer).text((pad, pad), text, font=font, fill=fill + (255,), stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    return layer, pad, width, ascent, descent


def _text(draw, xy, text, size, fill=WHITE, anchor="la"):
    layer, pad, width, ascent, descent = _sprite(str(text), max(8, round(size)), tuple(fill))
    x, y = xy
    x -= {"l": 0, "m": width / 2, "r": width}[anchor[0]]
    y -= {"a": 0, "m": (ascent + descent) / 2, "s": ascent}[anchor[1]]
    draw._image.paste(layer, (round(x - pad), round(y - pad)), layer)


def _wrap(text: str, size: int, width: float) -> list[str]:
    font, lines, line = _font(size), [], ""
    for word in str(text).split():
        trial = f"{line} {word}".strip()
        if line and font.getlength(trial) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line] if line else lines


def _ellipsize(line: str, size: int, width: float, force: bool = False) -> str:
    """`line` cut (at a word if it can) and ended with an ellipsis so it fits `width`."""
    font = _font(size)
    if not force and font.getlength(line) <= width:
        return line
    line = line.rstrip(" .,;:")
    while line and font.getlength(line + "\u2026") > width:
        cut = line.rstrip().rsplit(" ", 1)
        line = (cut[0] if len(cut) > 1 else line[:-1]).rstrip(" .,;:")
    return line + "\u2026"


def _fit(text, size, width: float, max_lines: int = 1, height: float | None = None, spacing: float = 1.15) -> tuple[list[str], int]:
    """(lines, font size): `text` wrapped and shrunk (down to 55% of `size`) until every line fits `width`, there are at most
    `max_lines` lines and, when given, they fit `height`. No word is dropped unless even the smallest size does not fit;
    then the last line ends with an ellipsis."""
    text = " ".join(str(text).split())
    s = max(8, round(size))
    lo = max(8, round(size * 0.55))
    while True:
        lines = _wrap(text, s, width)
        ok = len(lines) <= max_lines and all(_font(s).getlength(x) <= width for x in lines)
        if ok and (height is None or len(lines) * s * spacing <= height):
            return lines, s
        if s <= lo:
            break
        s = max(lo, s - max(1, s // 20))
    cap = max_lines if height is None else max(1, min(max_lines, int(height / (s * spacing))))
    merged = len(lines) > cap
    if merged:
        lines = lines[:cap - 1] + [" ".join(lines[cap - 1:])]
    out = [_ellipsize(x, s, width) for x in lines[:-1]]
    return out + [_ellipsize(lines[-1], s, width, force=merged)], s


def _number(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        raise ValueError(f"not a number: {x!r}") from None


def _fmt(x: float, decimals: int) -> str:
    return f"{x:,.{decimals}f}"


def _decimals(value) -> int:
    s = str(value)
    return len(s.split(".")[1]) if "." in s and "e" not in s.lower() else 0


# ---------- background ----------

def _background(path: Path | None, size: tuple[int, int]) -> np.ndarray:
    """A darkened RGB array DRIFT times the frame size; a plain dark gradient when there is no usable picture."""
    w, h = size
    bw, bh = round(w * DRIFT), round(h * DRIFT)
    image = None
    if path is not None:
        try:
            with Image.open(path) as im:
                image = im.convert("RGB")
        except (OSError, ValueError):
            image = None
    if image is None:
        ramp = np.linspace(34, 10, bh, dtype=np.float32)[:, None, None] * np.array([0.9, 1.1, 1.6], np.float32)
        return np.broadcast_to(ramp, (bh, bw, 3)).astype(np.uint8).copy()
    scale = max(bw / image.width, bh / image.height)  # cover, not stretch
    image = image.resize((max(bw, round(image.width * scale)), max(bh, round(image.height * scale))), Image.BILINEAR)
    left, top = (image.width - bw) // 2, (image.height - bh) // 2
    image = image.crop((left, top, left + bw, top + bh)).filter(ImageFilter.GaussianBlur(max(1, w // 640)))
    return (np.asarray(image, np.float32) * DARKEN).astype(np.uint8)


def _base_frame(bg: np.ndarray, size: tuple[int, int], t: float, seconds: float, direction: int) -> np.ndarray:
    """The background sliding slowly across `size`, with sub-pixel steps so it never judders."""
    w, h = size
    bh, bw = bg.shape[:2]
    p = t / seconds
    dx = (bw - w) * (p if direction > 0 else 1 - p)
    dy = (bh - h) * (0.5 + (p - 0.5) * 0.4)
    m = np.float32([[1, 0, -dx], [0, 1, -dy]])
    return cv2.warpAffine(bg, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


# ---------- the five scenes ----------
# Each draws one frame: (draw, image, beat, size, t, seconds, u) where u = min(size)/1080 scales sizes for any frame shape.

def _top(size) -> float:
    """Where the content starts: below the title lines."""
    w, h = size
    return h * (0.19 if h > w else 0.22)


def _bottom(size) -> float:
    """Where the content ends: above the band the captions use (nothing but the source line is drawn below 80%, 78% in Shorts)."""
    w, h = size
    return h * (0.76 if h > w else 0.78)


def _title(draw, beat, size, t, u):
    title = str(beat.get("title", "")).strip()
    if title:
        a = out_cubic(_window(t, 0.0, 0.4))
        w, h = size
        lines, fs = _fit(title, 60 * u, w * 0.86, 3 if h > w else 2)
        for i, line in enumerate(lines):
            _text(draw, (w / 2, h * (0.05 if h > w else 0.07) + i * fs * 1.17 + (1 - a) * 30 * u), line, fs, WHITE if a > 0.2 else GREY, "ma")


def _bars(draw, img, beat, size, t, seconds, u):
    items = beat["items"]
    unit = str(beat.get("unit", ""))
    w, h = size
    top, bottom = _top(size), _bottom(size)
    row = (bottom - top) / len(items)
    biggest = max(_number(i["value"]) for i in items) or 1.0
    best = max(range(len(items)), key=lambda k: _number(items[k]["value"]))
    x0, xmax = w * 0.08, w * 0.84
    gap = 14 * u
    vsize = min(row * 0.40 * 0.8, 44 * u)
    finals = []  # the value text at full length, shrunk to fit a third of the width
    for item in items:
        fin = f"{_fmt(_number(item['value']), _decimals(item['value']))} {unit}".strip()
        finals.append(_fit(fin, vsize, w * 0.30)[1])
    for item, fs in zip(items, finals):  # the longest bar leaves room for its own value text
        fin = f"{_fmt(_number(item['value']), _decimals(item['value']))} {unit}".strip()
        share = max(_number(item["value"]) / biggest, 0.05)
        xmax = min(xmax, x0 + (w * 0.96 - gap - _font(fs).getlength(fin) - x0) / share)
    for k, item in enumerate(items):
        value = _number(item["value"])
        grow = out_cubic(_window(t, 0.5 + 0.35 * k, 1.3))
        y = top + k * row
        a = out_cubic(_window(t, 0.4 + 0.35 * k, 0.3))
        lab, lsz = _fit(item["label"], min(row * 0.34, 44 * u), w * 0.84 - x0)
        _text(draw, (x0, y + (1 - a) * 12 * u), lab[0], lsz, WHITE if a > 0.3 else GREY, "la")
        by, bh = y + row * 0.40, row * 0.40
        length = max(1.0, (xmax - x0) * (value / biggest) * grow) if grow > 0 else 0
        if length:
            draw.rounded_rectangle((x0, by, x0 + length, by + bh), radius=bh / 3, fill=GOLD if k == best else STEEL)
            shown = _fmt(value * grow, _decimals(item["value"]))
            _text(draw, (x0 + length + gap, by + bh / 2), f"{shown} {unit}".strip(), finals[k], WHITE, "lm")


def _counter(draw, img, beat, size, t, seconds, u):
    w, h = size
    value = _number(beat["value"])
    k = out_expo(_window(t, 0.3, seconds * 0.62))
    shown = _fmt(value * k, _decimals(beat["value"]))
    pop = 1 + 0.10 * math.sin(_window(t, 0.3 + seconds * 0.62, 0.5) * math.pi)  # a small bump when it lands
    final = _fmt(value, _decimals(beat["value"]))
    base = min(240 * u, (w * 0.9) / max(1, len(final)) * 1.75)
    while base > 8 and _font(round(base * 1.10)).getlength(final) > w * 0.9:  # measured, so the landed number (with its bump) stays inside
        base *= 0.95
    big = base * pop
    _text(draw, (w / 2, h * 0.47), shown, big, GOLD, "mm")
    unit = str(beat.get("unit", "")).strip()
    if unit:
        a = out_cubic(_window(t, 0.6, 0.5))
        lines, fs = _fit(unit, 64 * u, w * 0.86, 2)
        for i, line in enumerate(lines):
            _text(draw, (w / 2, h * 0.47 + big * 0.78 + i * fs * 1.15 + (1 - a) * 20 * u), line, fs, WHITE if a > 0.3 else GREY, "ma")
    bar_w = w * 0.5 * out_cubic(_window(t, 0.2, 0.8))
    draw.rounded_rectangle((w / 2 - bar_w / 2, h * 0.47 - big * 0.72, w / 2 + bar_w / 2, h * 0.47 - big * 0.72 + 8 * u), radius=4, fill=STEEL)


def _timeline(draw, img, beat, size, t, seconds, u):
    events = beat["events"]
    w, h = size
    n = len(events)
    portrait = h > w
    if portrait:
        a0, a1 = (w * 0.2, _top(size) + h * 0.03), (w * 0.2, h * 0.68)
    else:
        a0, a1 = (w * 0.10, h * 0.50), (w * 0.90, h * 0.50)
    draw_t = _window(t, 0.2, seconds * 0.62)
    prog = out_cubic(draw_t) if draw_t < 1 else 1.0
    px = lambda f: (a0[0] + (a1[0] - a0[0]) * f, a0[1] + (a1[1] - a0[1]) * f)  # noqa: E731
    draw.line([px(0), px(prog)], fill=STEEL, width=max(3, round(8 * u)))
    for k, ev in enumerate(events):
        f = k / (n - 1) if n > 1 else 0.5
        at = (0.2 + seconds * 0.62 * _inv_out_cubic(f)) if f > 0 else 0.2  # when the growing line reaches the marker
        pop = _window(t, at, 0.45)
        if pop <= 0:
            continue
        cx, cy = px(f)
        r = 22 * u * out_back(pop)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=GOLD, outline=WHITE, width=max(2, round(4 * u)))
        year, label = str(ev.get("year", "")), str(ev["label"])
        slide = (1 - out_cubic(pop)) * 24 * u
        if portrait:
            room = w * 0.96 - (cx + 48 * u)
            (year,), ysz = _fit(year, 54 * u, room)
            lines, fs = _fit(label, 38 * u, room, 3)
            _text(draw, (cx + 48 * u, cy - 12 * u + slide), year, ysz, GOLD, "ls")
            for i, line in enumerate(lines):
                _text(draw, (cx + 48 * u, cy + 22 * u + i * fs * 1.16 + slide), line, fs, WHITE, "la")
        else:
            up = k % 2 == 0
            gap = h * 0.07
            room = min(w * 0.34, w * 0.8 / max(1, n - 1) * 1.8)  # labels on one side are two steps apart
            lines, fs = _fit(label, 36 * u, room, 3)
            (year,), ysz = _fit(year, 56 * u, room)
            half = max(_font(fs).getlength(x) for x in lines) / 2
            half = max(half, _font(ysz).getlength(year) / 2)
            cx = min(max(cx, w * 0.04 + half), w * 0.96 - half)  # the text never runs off the screen edge
            step = fs * 1.17
            if up:
                _text(draw, (cx, cy - gap - ysz - len(lines) * step - slide), year, ysz, GOLD, "ms")
                for i, line in enumerate(lines):
                    _text(draw, (cx, cy - gap - len(lines) * step + i * step - slide), line, fs, WHITE, "ma")
            else:
                _text(draw, (cx, cy + gap + ysz + slide), year, ysz, GOLD, "ms")
                for i, line in enumerate(lines):
                    _text(draw, (cx, cy + gap + ysz * 1.25 + i * step + slide), line, fs, WHITE, "ma")


def _inv_out_cubic(y: float) -> float:
    return 1 - (1 - _clamp(y)) ** (1 / 3)


def _edge(c, d, hw, hh):
    """Distance along unit vector d from a box centre c to the box's edge."""
    return min(hw / abs(d[0]) if d[0] else math.inf, hh / abs(d[1]) if d[1] else math.inf)


def _process(draw, img, beat, size, t, seconds, u):
    steps = beat["steps"]
    w, h = size
    n = len(steps)
    portrait = h > w
    cols = 1 if portrait else (n if n <= 4 else 3)
    rows = math.ceil(n / cols)
    left, right, top, bottom = w * 0.07, w * 0.93, _top(size), _bottom(size)
    bw = (right - left) / cols * (0.78 if cols > 1 else 0.70)
    bh = min((bottom - top) / rows * 0.62, 260 * u)
    centres = []
    for k in range(n):
        r, c = divmod(k, cols)
        if r % 2 and cols > 1:  # snake: the second row runs right to left so each arrow stays short
            c = cols - 1 - c
        centres.append((left + (right - left) * (c + 0.5) / cols, top + (bottom - top) * (r + 0.5) / rows))
    appear = [0.5 + 0.75 * k for k in range(n)]
    for k in range(1, n):  # arrows first, so the boxes cover their ends
        p = out_cubic(_window(t, appear[k] - 0.35, 0.35))
        if p <= 0:
            continue
        (x0, y0), (x1, y1) = centres[k - 1], centres[k]
        length = math.hypot(x1 - x0, y1 - y0)
        d = ((x1 - x0) / length, (y1 - y0) / length)
        s, e = _edge((x0, y0), d, bw / 2, bh / 2) + 8 * u, length - _edge((x1, y1), d, bw / 2, bh / 2) - 8 * u
        if e <= s:
            continue
        tip = (x0 + d[0] * (s + (e - s) * p), y0 + d[1] * (s + (e - s) * p))
        draw.line([(x0 + d[0] * s, y0 + d[1] * s), tip], fill=GOLD, width=max(3, round(8 * u)))
        if p >= 0.98:
            hd, side = 22 * u, (-d[1], d[0])
            draw.polygon([tip, (tip[0] - d[0] * hd + side[0] * hd * 0.6, tip[1] - d[1] * hd + side[1] * hd * 0.6),
                          (tip[0] - d[0] * hd - side[0] * hd * 0.6, tip[1] - d[1] * hd - side[1] * hd * 0.6)], fill=GOLD)
    for k, step in enumerate(steps):
        pop = _window(t, appear[k], 0.45)
        if pop <= 0:
            continue
        s = out_back(pop)
        cx, cy = centres[k]
        hw, hh = bw / 2 * s, bh / 2 * s
        draw.rounded_rectangle((cx - hw, cy - hh, cx + hw, cy + hh), radius=18 * u, fill=NAVY, outline=GOLD, width=max(2, round(4 * u)))
        if pop < 0.7:
            continue
        r = 26 * u
        draw.ellipse((cx - hw + 14 * u, cy - hh + 14 * u, cx - hw + 14 * u + 2 * r, cy - hh + 14 * u + 2 * r), fill=GOLD)
        _text(draw, (cx - hw + 14 * u + r, cy - hh + 14 * u + r), str(k + 1), 34 * u, (0, 0, 0), "mm")
        lines, size_px = _fit(step["label"], 44 * u, bw * 0.86, 4, height=bh * 0.62)
        y = cy + bh * 0.08 - len(lines) * size_px * 1.15 / 2 + size_px * 0.6
        for i, line in enumerate(lines):
            _text(draw, (cx, y + i * size_px * 1.15), line, size_px, WHITE, "mm")


@lru_cache(maxsize=1)
def _land() -> list:
    """Every country ring of the cached Natural Earth file as float arrays of (lon, lat); empty when it is not cached."""
    try:
        features = json.loads(LAND_FILE.read_text(encoding="utf-8"))["features"]
    except (OSError, ValueError, KeyError):
        return []
    rings = []
    for f in features:
        g = f.get("geometry") or {}
        polys = [g["coordinates"]] if g.get("type") == "Polygon" else g.get("coordinates", []) if g.get("type") == "MultiPolygon" else []
        rings += [np.array([(p[0], p[1]) for p in poly[0]], np.float32) for poly in polys if poly]
    return rings


def _route_points(points, panel):
    """Pixel positions of the route's points inside `panel` (x0, y0, x1, y1), plus the lon/lat -> pixel function."""
    x0, y0, x1, y1 = panel
    pw, ph = x1 - x0, y1 - y0
    if all("lat" in p and "lon" in p for p in points):
        lats, lons = [_number(p["lat"]) for p in points], [_number(p["lon"]) for p in points]
        cy = sum(lats) / len(lats)
        k = max(0.2, math.cos(math.radians(cy)))
        span_x = max((max(lons) - min(lons)) * k, 6.0) * 1.5
        span_y = max(max(lats) - min(lats), 6.0) * 1.5
        scale = min(pw / span_x, ph / span_y)  # pixels per degree of latitude
        cx, cyy = (max(lons) + min(lons)) / 2, (max(lats) + min(lats)) / 2

        def to_px(lon, lat):
            return x0 + pw / 2 + (lon - cx) * k * scale, y0 + ph / 2 - (lat - cyy) * scale
        return [to_px(lo, la) for lo, la in zip(lons, lats)], to_px
    n = len(points)  # no coordinates: an even zig-zag across the panel
    return [(x0 + pw * (0.1 + 0.8 * i / max(1, n - 1)), y0 + ph * (0.35 if i % 2 == 0 else 0.65)) for i in range(n)], None


def _map_static(size, panel, to_px):
    """The map panel (ocean, graticule, land when cached) drawn once as an RGB image of the whole frame."""
    w, h = size
    x0, y0, x1, y1 = (round(v) for v in panel)
    layer = Image.new("RGB", (x1 - x0, y1 - y0), (22, 46, 76))
    d = ImageDraw.Draw(layer)
    step = (x1 - x0) // 8
    for gx in range(0, x1 - x0, max(step, 8)):
        d.line([(gx, 0), (gx, y1 - y0)], fill=(32, 62, 98), width=1)
    for gy in range(0, y1 - y0, max(step, 8)):
        d.line([(0, gy), (x1 - x0, gy)], fill=(32, 62, 98), width=1)
    if to_px:
        (ax, ay), (bx, by) = to_px(0.0, 0.0), to_px(1.0, 1.0)
        sx, sy, ox, oy = bx - ax, by - ay, ax - x0, ay - y0
        for ring in _land():
            xs = ring[:, 0] * sx + ox
            ys = ring[:, 1] * sy + oy
            if xs.max() < 0 or xs.min() > x1 - x0 or ys.max() < 0 or ys.min() > y1 - y0:
                continue
            d.polygon(list(zip(xs.tolist(), ys.tolist())), fill=(86, 100, 96), outline=(58, 70, 66))
    return layer


def _map_route(draw, img, beat, size, t, seconds, u, state):
    points = beat["points"]
    w, h = size
    panel = (w * 0.05, _top(size), w * 0.95, _bottom(size))
    if "layer" not in state:
        pts, to_px = _route_points(points, panel)
        state.update(pts=pts, layer=_map_static(size, panel, to_px), panel=panel)
    layer, pts = state["layer"], state["pts"]
    img.paste(layer, (round(panel[0]), round(panel[1])))
    draw.rectangle(tuple(round(v) for v in panel), outline=(120, 140, 160), width=max(2, round(3 * u)))
    n = len(pts)
    total = _window(t, 0.4, seconds * 0.70)
    prog = out_cubic(total) * (n - 1)
    for i in range(1, n):
        f = _clamp(prog - (i - 1))
        if f <= 0:
            break
        (ax, ay), (bx, by) = pts[i - 1], pts[i]
        end = (ax + (bx - ax) * f, ay + (by - ay) * f)
        draw.line([(ax, ay), end], fill=GOLD, width=max(4, round(9 * u)))
    for i, (px, py) in enumerate(pts):
        at = 0.4 if i == 0 else 0.4 + seconds * 0.70 * _inv_out_cubic(i / (n - 1))
        pop = _window(t, at - 0.05, 0.45)
        if pop <= 0:
            continue
        r = 17 * u * out_back(pop)
        draw.ellipse((px - r, py - r, px + r, py + r), fill=WHITE, outline=GOLD, width=max(3, round(5 * u)))
        lines, fs = _fit(points[i]["label"], 40 * u, (panel[2] - panel[0]) * 0.36, 2)
        step = fs * 1.15
        block = len(lines) * step + 6 * u
        room_above = py - 30 * u - block >= panel[1] + 4 * u
        room_below = py + 30 * u + block <= panel[3] - 4 * u
        above = (room_above or not room_below) if i % 2 == 0 else (not room_below and room_above)
        half = max(_font(fs).getlength(x) for x in lines) / 2
        lx = min(max(px, panel[0] + 8 * u + half), panel[2] - 8 * u - half)
        for j, line in enumerate(lines):
            if above:
                _text(draw, (lx, py - 30 * u - (len(lines) - 1 - j) * step), line, fs, WHITE, "ms")
            else:
                _text(draw, (lx, py + 30 * u + j * step), line, fs, WHITE, "ma")
    if prog < n - 1:  # a pulse on the head of the line
        i = min(int(prog), n - 2)
        f = prog - i
        hx, hy = pts[i][0] + (pts[i + 1][0] - pts[i][0]) * f, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * f
        r = (11 + 6 * math.sin(t * 14)) * u
        draw.ellipse((hx - r, hy - r, hx + r, hy + r), fill=GOLD)


DRAWERS = {"compare_bars": _bars, "counter": _counter, "timeline": _timeline, "process": _process, "map_route": _map_route}
REQUIRED = {"compare_bars": "items", "timeline": "events", "process": "steps", "map_route": "points", "counter": "value"}
MAX_ITEMS = 6


def duration(beat: dict) -> float:
    """Seconds the clip runs: a few for a counter, a little more for each item the others reveal."""
    kind = beat.get("type")
    n = len(beat.get(REQUIRED.get(kind, ""), [])) if kind != "counter" else 0
    return {
        "counter": 4.0,
        "compare_bars": min(6.0, 3.2 + 0.4 * n),
        "timeline": min(6.0, 3.2 + 0.5 * n),
        "process": min(6.0, 2.6 + 0.8 * n),
        "map_route": min(6.0, 3.6 + 0.5 * n),
    }[kind]


def _validate(beat: dict) -> None:
    kind = beat.get("type")
    if kind not in DRAWERS:
        raise ValueError(f"unknown beat type {kind!r}")
    data = beat.get(REQUIRED[kind])
    if kind == "counter":
        _number(data)
        return
    low = 1 if kind == "compare_bars" else 2
    if not isinstance(data, list) or not low <= len(data) <= MAX_ITEMS:
        raise ValueError(f"{kind} needs {low} to {MAX_ITEMS} {REQUIRED[kind]}")
    key = "label"
    if not all(isinstance(x, dict) and key in x for x in data):
        raise ValueError(f"every entry of {REQUIRED[kind]} needs a {key!r}")
    if kind == "compare_bars":
        unit = str(beat.get("unit", "")).lower()
        units = {str(x["unit"]).strip().lower() for x in data if x.get("unit")}
        if "/" in unit or " or " in unit or len(units) > 1:
            raise ValueError("bars need one unit")
        for x in data:
            _number(x.get("value"))
    if kind == "map_route":  # a coordinate given must be a number; missing ones are spaced evenly
        for x in data:
            for k in ("lat", "lon"):
                if x.get(k) is not None:
                    _number(x[k])


def _open(out: Path, size: tuple[int, int]) -> subprocess.Popen:
    return subprocess.Popen(
        [ffmpeg_exe(), "-y", "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{size[0]}x{size[1]}", "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS), "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )


def _source_line(draw, beat, size, t, u):
    source = str(beat.get("source", "")).strip()
    if source:
        w, h = size
        _text(draw, (w * 0.05, h * 0.955), f"Source: {source}"[:110], 24 * u, GREY, "lm")


def render(beat: dict, background: Path | None, size: tuple[int, int], out: Path) -> Path:
    """The clip for one data beat, written at `out` (mp4, 30 fps, no sound).

    A beat without usable data gives back the background picture instead, when there is one.
    """
    try:
        _validate(beat)
    except ValueError:
        if background is not None:
            return background
        raise
    w, h = size
    seconds = duration(beat)
    u = min(w, h) / 1080
    bg = _background(background, size)
    draw_scene = DRAWERS[beat["type"]]
    state: dict = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    proc = _open(out, size)
    try:
        for n in range(round(seconds * FPS)):
            t = n / FPS
            img = Image.fromarray(_base_frame(bg, size, t, seconds, 1 if beat["type"] != "timeline" else -1))
            draw = ImageDraw.Draw(img)
            _title(draw, beat, size, t, u)
            if beat["type"] == "map_route":
                draw_scene(draw, img, beat, size, t, seconds, u, state)
            else:
                draw_scene(draw, img, beat, size, t, seconds, u)
            _source_line(draw, beat, size, t, u)
            proc.stdin.write(img.tobytes())
        proc.stdin.close()
        if proc.wait() != 0:
            raise RuntimeError("ffmpeg failed while writing a data scene")
    except BrokenPipeError:
        proc.wait()
        raise RuntimeError("ffmpeg failed while writing a data scene") from None
    finally:
        if proc.poll() is None:
            proc.kill()
    return out
