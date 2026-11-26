"""More free photo sources, each returning the records images.pick_image reads (key, url, page_url, author,
licence, site, words, title_words, width, height). Only items that allow commercial use with modification.

Endpoints checked live on 26 Nov 2026:
- Openverse   https://api.openverse.org/v1/images/ (no key): works; "license" is a short code (by, by-sa, cc0, pdm...).
- Pixabay     https://pixabay.com/api/ (key): works; "tags" is a comma list, "largeImageURL" is the 1280 px file.
- Pexels      https://api.pexels.com/v1/search (key): written from the public docs, NOT checked live (no key yet).
- The Met     the old /v1/search was retired on 2026-10-01; /v1.1/search (IDs) + /v1/objects/<id> works.
- Art Institute of Chicago: api.artic.edu answers every script with a Cloudflare "Just a moment" page (403), so it is dropped.

Every function returns [] on any network or format problem; none may print or raise the key-bearing URL.
"""
import hashlib
import threading
import json
import time
from pathlib import Path

import httpx

from autopilot.images import CACHE_SECONDS, MIN_WIDTH, _text, _words

AGENT = "autopilot-video-pipeline/0.1"
MET_LOOKUPS = 8  # objects fetched per search


def _get(client: httpx.Client, url: str, **kwargs) -> httpx.Response:
    headers = {"User-Agent": AGENT, **kwargs.pop("headers", {})}
    r = client.get(url, headers=headers, **kwargs)
    r.raise_for_status()
    return r


def _cached(name: str, query: str, cache_dir: Path, fetch):
    """The saved raw answer for this query when under a week old, else fetch() saved to disk."""
    path = cache_dir / f"{name}_search_{hashlib.sha1(query.encode('utf-8')).hexdigest()}.json"
    if path.exists() and time.time() - path.stat().st_mtime < CACHE_SECONDS:
        return json.loads(path.read_text(encoding="utf-8"))
    data = fetch()
    cache_dir.mkdir(parents=True, exist_ok=True)
    _part = path.with_name(path.name + f".{threading.get_ident()}.part")
    _part.write_text(json.dumps(data), encoding="utf-8")
    _part.replace(path)
    return data


def _key(prefix: str, ident) -> str:
    return f"{prefix}_{hashlib.sha1(str(ident).encode('utf-8')).hexdigest()[:16]}.jpg"


ERRORS = (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError, OSError, AttributeError)


def openverse_ok(code: str) -> bool:
    """Public domain, CC0, CC BY and CC BY-SA; never non-commercial or no-derivatives."""
    code = (code or "").lower().strip()
    if code in ("cc0", "pdm", "publicdomain"):
        return True
    parts = code.split("-")
    return parts[0] == "by" and not {"nc", "nd"} & set(parts)


def _openverse_licence(item: dict) -> str:
    code = item["license"].lower()
    if code == "pdm":
        return "Public domain"
    if code == "cc0":
        return "CC0"
    return f"CC {code.upper()} {item.get('license_version') or ''}".strip()


def openverse_search(query: str, cache_dir: Path, client: httpx.Client) -> list[dict]:
    query = query.strip()[:120]
    if not query:
        return []
    try:
        data = _cached("openverse", query, cache_dir, lambda: _get(client, "https://api.openverse.org/v1/images/", params={
            "q": query, "license_type": "commercial,modification", "page_size": 20,
        }).json()["results"])
        found = []
        for item in data:
            if not openverse_ok(item.get("license", "")) or item.get("mature") or not item.get("url"):
                continue
            if (item.get("width") or 0) < MIN_WIDTH or (item.get("filetype") or "jpg").lower() not in ("jpg", "jpeg", "png"):
                continue
            title = _text(item.get("title", ""))
            tags = " ".join(t.get("name", "") if isinstance(t, dict) else str(t) for t in item.get("tags") or [])
            found.append({
                "key": _key("openverse", item["id"]),
                "url": item["url"],
                "page_url": item.get("foreign_landing_url") or item.get("detail_url", ""),
                "author": item.get("creator") or "unknown",
                "licence": _openverse_licence(item),
                "site": "Openverse",
                "preview": item.get("thumbnail") or "",
                "words": _words(f"{title} {tags}"),
                "title_words": _words(title),
                "width": item["width"],
                "height": item.get("height", 0),
            })
        return found
    except ERRORS:
        return []


def pixabay_photo_search(query: str, cache_dir: Path, api_key: str, client: httpx.Client) -> list[dict]:
    query = query.strip()[:100]
    if not query or not api_key:
        return []
    try:
        data = _cached("pixabay_photo", query, cache_dir, lambda: _get(client, "https://pixabay.com/api/", params={
            "key": api_key, "q": query, "image_type": "photo", "per_page": 20, "safesearch": "true",
        }).json()["hits"])
        found = []
        for hit in data:
            if hit.get("isAiGenerated") or not hit.get("largeImageURL") or (hit.get("imageWidth") or 0) < MIN_WIDTH:
                continue
            tags = _words(hit.get("tags", ""))
            found.append({
                "key": _key("pixabay", hit["id"]),
                "url": hit["largeImageURL"],
                "page_url": hit["pageURL"],
                "author": hit.get("user") or "unknown",
                "licence": "Pixabay Content Licence",
                "site": "Pixabay",
                "preview": hit.get("previewURL") or hit.get("webformatURL") or "",
                "words": tags,
                "title_words": tags,  # the tags are the whole description
                "width": hit["imageWidth"],
                "height": hit.get("imageHeight", 0),
            })
        return found
    except ERRORS:
        return []


def pexels_photo_search(query: str, cache_dir: Path, api_key: str, client: httpx.Client) -> list[dict]:
    query = query.strip()[:100]
    if not query or not api_key:
        return []
    try:
        data = _cached("pexels_photo", query, cache_dir, lambda: _get(
            client, "https://api.pexels.com/v1/search", params={"query": query, "per_page": 15},
            headers={"Authorization": api_key},
        ).json()["photos"])
        found = []
        for photo in data:
            src = photo["src"]
            url = src.get("large2x") or src.get("original")
            if not url or (photo.get("width") or 0) < MIN_WIDTH:
                continue
            about = _words(_text(photo.get("alt", "")))
            found.append({
                "key": _key("pexels", photo["id"]),
                "url": url,
                "page_url": photo["url"],
                "author": photo.get("photographer") or "unknown",
                "licence": "Pexels licence",
                "site": "Pexels",
                "preview": src.get("small") or src.get("medium") or "",
                "words": about,
                "title_words": about,
                "width": photo["width"],
                "height": photo.get("height", 0),
            })
        return found
    except ERRORS:
        return []


def met_search(query: str, cache_dir: Path, client: httpx.Client) -> list[dict]:
    """Public-domain objects of The Metropolitan Museum of Art that have a picture."""
    query = query.strip()[:100]
    if not query:
        return []

    def fetch():
        ids = _get(client, "https://collectionapi.metmuseum.org/public/collection/v1.1/search", params={
            "hasImages": "true", "q": query,
        }).json().get("objectIDs") or []
        objects = []
        for ident in ids[:MET_LOOKUPS]:
            o = _get(client, f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{ident}").json()
            objects.append({k: o.get(k) for k in (
                "objectID", "title", "isPublicDomain", "primaryImage", "artistDisplayName", "objectURL", "tags", "objectName", "primaryImageSmall",
            )})
        return objects

    try:
        data = _cached("met", query, cache_dir, fetch)
        found = []
        for o in data:
            if not o.get("isPublicDomain") or not o.get("primaryImage") or not o.get("objectURL"):
                continue
            title = _text(o.get("title") or "")
            tags = " ".join(t.get("term", "") for t in o.get("tags") or [])
            found.append({
                "key": _key("met", o["objectID"]),
                "url": o["primaryImage"],
                "page_url": o["objectURL"],
                "author": o.get("artistDisplayName") or "unknown artist",
                "licence": "Public domain",
                "site": "The Metropolitan Museum of Art",
                "preview": o.get("primaryImageSmall") or "",
                "words": _words(f"{title} {tags} {o.get('objectName') or ''}"),
                "title_words": _words(title),
                "width": MIN_WIDTH,  # not reported by the search; the files are large
                "height": 0,
            })
        return found
    except ERRORS:
        return []
