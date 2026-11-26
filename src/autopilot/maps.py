"""Maps drawn by code from Natural Earth country shapes, for shots like "map: Egypt".

Data: Natural Earth 1:50m Admin 0 countries, GeoJSON, at the tagged version v5.1.2 of
https://github.com/nvkelso/natural-earth-vector (file geojson/ne_50m_admin_0_countries.geojson, about 3 MB).
Licence: https://www.naturalearthdata.com/about/terms-of-use/ ("in the public domain ... personal, educational,
and commercial purposes"). Natural Earth draws disputed borders as it sees fit; the map only highlights a country.
"""
import hashlib
import json
import math
import re
import threading
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

from autopilot.images import STILL_SECONDS, _words
from autopilot.models import Clip
from autopilot.render import BOLD_FONTS
from autopilot.research import get

DATA_URL = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson/ne_50m_admin_0_countries.geojson"
SIZE = (1920, 1080)
OCEAN, LAND, BORDER, HIGHLIGHT = (24, 52, 84), (96, 108, 100), (60, 70, 66), (232, 160, 48)
MIN_SPAN = 8.0  # degrees: a small country is shown with its surroundings
MARGIN = 1.6  # the country's box plus 60%
_loaded: dict[str, dict] = {}  # the shapes are read once per run


def country_names(cache_dir: Path, client: httpx.Client) -> dict[str, dict]:
    """Lower-case NAME, NAME_LONG and ADMIN of every country -> its GeoJSON feature. Downloaded once into the cache."""
    key = str(cache_dir)
    if key not in _loaded:
        path = cache_dir / "natural_earth_50m_countries.geojson"
        if not path.exists():
            r = get(client, DATA_URL)
            cache_dir.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + f".{threading.get_ident()}.part")
            part.write_bytes(r.content)
            part.replace(path)
        names: dict[str, dict] = {}
        for feature in json.loads(path.read_text(encoding="utf-8"))["features"]:
            for field in ("NAME", "NAME_LONG", "ADMIN"):
                value = feature["properties"].get(field)
                if value:
                    names.setdefault(value.lower(), feature)
        _loaded[key] = names
    return _loaded[key]


def _polygons(feature: dict) -> list[list[list[tuple[float, float]]]]:
    """Each piece of a country as its rings: the outline first, then any holes (an enclave such as Lesotho)."""
    g = feature["geometry"]
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"] if g["type"] == "MultiPolygon" else []
    return [[[(p[0], p[1]) for p in ring] for ring in poly] for poly in polys if poly]


def _box(ring):
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _font(size: int):
    font = next((f for f in BOLD_FONTS if f.exists()), None)
    try:
        return ImageFont.truetype(str(font), size) if font else ImageFont.load_default(size=size)
    except OSError:
        return ImageFont.load_default(size=size)


def draw_map(name: str, cache_dir: Path, client: httpx.Client) -> Path | None:
    """A 1920x1080 PNG of the world with the named country highlighted; None when the name is unknown."""
    try:
        names = country_names(cache_dir, client)
    except (httpx.HTTPError, OSError, ValueError, KeyError):
        return None
    target = names.get(name.strip().lower())
    if target is None:
        return None
    out = cache_dir / "maps" / f"{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}.png"
    if out.exists():
        return out
    # fit the largest piece, not the whole country: France, the USA and Norway have far-away parts
    boxes = [_box(poly[0]) for poly in _polygons(target)]
    x0, y0, x1, y1 = max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    w, h = max(x1 - x0, MIN_SPAN) * MARGIN, max(y1 - y0, MIN_SPAN) * MARGIN
    h = min(h, 170.0)
    cy = max(-85 + h / 2, min(85 - h / 2, cy))
    k = math.cos(math.radians(cy))  # a degree of longitude is shorter away from the equator
    wu = w * k
    if wu / h < SIZE[0] / SIZE[1]:  # widen to 16:9 rather than stretch
        wu = h * SIZE[0] / SIZE[1]
    else:
        h = wu * SIZE[1] / SIZE[0]
    w = wu / k
    left, top = cx - w / 2, cy + h / 2
    sx, sy = SIZE[0] / w, SIZE[1] / h

    image = Image.new("RGB", SIZE, OCEAN)
    draw = ImageDraw.Draw(image)
    seen = set()
    for feature in [*names.values(), target]:  # the target last, so its colour is never covered
        if id(feature) in seen:
            continue
        seen.add(id(feature))
        mine = feature is target
        for ring, *holes in _polygons(feature):
            bx0, by0, bx1, by1 = _box(ring)
            if by1 < top - h or by0 > top:
                continue
            for off in (-360, 0, 360):  # Natural Earth cuts shapes at the date line: draw each also a world over
                if bx1 + off < left or bx0 + off > left + w:
                    continue
                def place(points):
                    return [((x + off - left) * sx, (top - y) * sy) for x, y in points]

                draw.polygon(place(ring), fill=HIGHLIGHT if mine else LAND, outline=BORDER)
                for hole in holes if mine else ():
                    draw.polygon(place(hole), fill=LAND, outline=BORDER)
    label = name.strip().title()
    # stills are zoomed and panned edge to edge, so keep the label inside the part that is always on screen
    draw.text((SIZE[0] // 6, SIZE[1] // 10), label, font=_font(96), fill=(255, 255, 255), stroke_width=4, stroke_fill=(0, 0, 0))
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)
    return out


def map_clip(name: str, cache_dir: Path, client: httpx.Client) -> Clip | None:
    path = draw_map(name, cache_dir, client)
    if path is None:
        return None
    return Clip(
        path, "https://www.naturalearthdata.com/", "Map: Natural Earth (public domain)", STILL_SECONDS,
        frozenset(_words(name)),
    )
