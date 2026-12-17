"""Public NASA photos from the NASA Image and Video Library, for the science niche.

API: https://images-api.nasa.gov/search?q=<query>&media_type=image (no key). Each item has "data" (nasa_id, title,
description, keywords, center, photographer, secondary_creator) and "links", one per file size with its width and
size: ~large.jpg, ~medium.jpg, ~small.jpg, ~thumb.jpg and ~orig.jpg (checked on a real response, 18 Nov 2026).
Usage: https://www.nasa.gov/nasa-brand-center/images-and-media/ says NASA content used in a factual manner that
does not imply endorsement needs no permission, and NASA should be credited. Some items carry third-party
rights; the credit line names the photographer or centre so the owner can check.
"""
import hashlib
import threading
import json
import time
from pathlib import Path
from urllib.parse import quote

import httpx

from autopilot import calllog
from autopilot.images import CACHE_SECONDS, MIN_WIDTH, _text, _words
from autopilot.research import get

API = "https://images-api.nasa.gov/search"
MAX_ORIG_BYTES = 15_000_000


def _file(links: list[dict]) -> dict | None:
    """The ~large.jpg when it is wide enough, else a JPEG original that is wide enough and not huge, else nothing."""
    by_size = {}
    for link in links:
        href = link.get("href", "").lower()
        for size in ("large", "orig"):
            if href.endswith(f"~{size}.jpg"):
                by_size[size] = link
    large, orig = by_size.get("large"), by_size.get("orig")
    if large and large.get("width", 0) >= MIN_WIDTH:
        return large
    if orig and orig.get("width", 0) >= MIN_WIDTH and orig.get("size", 0) <= MAX_ORIG_BYTES:
        return orig
    return None


def search(query: str, cache_dir: Path, client: httpx.Client) -> list[dict]:
    """Photos for a query, as the same records images.pick_image reads; [] on any network or format problem."""
    query = query.strip()[:120]
    if not query:
        return []
    cached = cache_dir / f"nasa_search_{hashlib.sha1(query.encode('utf-8')).hexdigest()}.json"
    try:
        if cached.exists() and time.time() - cached.stat().st_mtime < CACHE_SECONDS:
            items = json.loads(cached.read_text(encoding="utf-8"))
        else:
            r = get(client, API, params={"q": query, "media_type": "image"})
            items = r.json()["collection"]["items"]
            cache_dir.mkdir(parents=True, exist_ok=True)
            _part = cached.with_name(cached.name + f".{threading.get_ident()}.part")
            _part.write_text(json.dumps(items), encoding="utf-8")
            _part.replace(cached)
        found = []
        for item in items:
            data = item["data"][0]
            link = _file(item.get("links", []))
            if link is None or data.get("media_type") != "image":
                continue
            title = _text(data.get("title", ""))
            about = " ".join([title, _text(data.get("description", ""))[:500], " ".join(data.get("keywords", []))])
            found.append({
                "key": f"nasa_{hashlib.sha1(data['nasa_id'].encode('utf-8')).hexdigest()[:16]}.jpg",
                "url": link["href"],
                "page_url": f"https://images.nasa.gov/details/{quote(data['nasa_id'])}",
                "author": data.get("secondary_creator") or data.get("photographer") or data.get("center") or "NASA",
                "licence": "NASA media usage guidelines",
                "site": "NASA Image and Video Library",
                "words": _words(about),
                "title_words": _words(title),
                "preview": link["href"].replace("~large.jpg", "~small.jpg") if link["href"].lower().endswith("~large.jpg") else "",
                "width": link.get("width", 0),
                "height": link.get("height", 0),
            })
        return found
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError, OSError):
        calllog.source_error("nasa")
        return []
