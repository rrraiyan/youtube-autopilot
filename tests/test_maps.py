import json

import httpx
from PIL import Image

from autopilot import maps


def _square(name, x0, y0, x1, y1, extra=()):
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    polys = [[ring], *extra]
    return {
        "type": "Feature", "properties": {"NAME": name, "NAME_LONG": name + " Republic", "ADMIN": name},
        "geometry": {"type": "MultiPolygon", "coordinates": polys},
    }


def _client(features, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(str(request.url))
        return httpx.Response(200, content=json.dumps({"features": features}).encode())
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_map_draws_known_country(tmp_path):
    client = _client([_square("Aland", 0, 0, 10, 10), _square("Bland", 12, 0, 22, 10)])
    path = maps.draw_map("aland", tmp_path, client)
    image = Image.open(path)
    assert image.size == (1920, 1080)
    colours = {c for _, c in image.getcolors(maxcolors=10**6)}
    assert maps.HIGHLIGHT in colours and maps.LAND in colours
    assert maps.draw_map("Aland Republic", tmp_path, client) is not None  # NAME_LONG works too


def test_map_unknown_name_none_and_data_downloaded_once(tmp_path):
    seen = []
    client = _client([_square("Aland", 0, 0, 10, 10)], seen)
    assert maps.draw_map("Narnia", tmp_path, client) is None
    maps.draw_map("Aland", tmp_path, client)
    assert len(seen) == 1
    assert "v5.1.2" in seen[0]


def test_map_download_failure_gives_none(tmp_path):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert maps.draw_map("Aland", tmp_path, client) is None


def test_map_dateline_shift(tmp_path):
    # Natural Earth stores a country over the date line as two shapes, 170..180 and -180..-170
    ring2 = [[-180, 0], [-170, 0], [-170, 10], [-180, 10], [-180, 0]]
    client = _client([_square("Fiji", 170, 0, 180, 10, extra=[[ring2]])])
    image = Image.open(maps.draw_map("Fiji", tmp_path, client)).convert("RGB")
    row = [image.getpixel((x, 540)) for x in range(1920)]
    first = row.index(maps.HIGHLIGHT)
    shape = row[first + 3 : -3]  # one shape to the right edge, apart from the thin seam where the two pieces meet
    assert first > 0 and sum(p != maps.HIGHLIGHT for p in shape) <= 6 and len(shape) > 1000
    assert row[2] != maps.HIGHLIGHT


def test_map_clip_credit(tmp_path):
    clip = maps.map_clip("Aland", tmp_path, _client([_square("Aland", 0, 0, 10, 10)]))
    assert "Natural Earth" in clip.author and clip.seconds > 1e6 and "aland" in clip.tags
