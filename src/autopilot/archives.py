"""More free photo sources, each returning the records images.pick_image reads (key, url, page_url, author,
licence, site, words, title_words, width, height). Only items that allow commercial use with modification.

Endpoints checked live on 26 Nov 2026:
- Openverse   https://api.openverse.org/v1/images/ (anonymous, or signed in with OPENVERSE_CLIENT_ID/SECRET for the higher limit): works; "license" is a short code (by, by-sa, cc0, pdm...).
- Pixabay     https://pixabay.com/api/ (key): works; "tags" is a comma list, "largeImageURL" is the 1280 px file.
- Pexels      https://api.pexels.com/v1/search (key): written from the public docs, NOT checked live (no key yet).
- The Met     the old /v1/search was retired on 2026-10-01; /v1.1/search (IDs) + /v1/objects/<id> works.
- Art Institute of Chicago: api.artic.edu answers every script with a Cloudflare "Just a moment" page (403), so it is dropped.

Video (Internet Archive and Wikimedia Commons, no key), commercial-use licences only: public domain, CC0, CC BY, CC BY-SA.
Both were checked live on 16 Dec 2026: Internet Archive advancedsearch + /metadata/<id> (its licenseurl field says the licence),
Commons generator=search with prop=videoinfo&viprop=derivatives (smaller transcodes of each file).

Every function returns [] on any network or format problem; none may print or raise the key-bearing URL.
"""
import hashlib
import os
import threading
import json
import re
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

from autopilot import calllog
from autopilot.footage import Candidate, pick_clip
from autopilot.models import Clip
from autopilot.images import API as COMMONS_API, CACHE_SECONDS, MIN_WIDTH, _text, _words, allowed_licence
from autopilot.research import get as research_get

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


OPENVERSE_OFF = threading.Event()  # Openverse throttled this machine (anonymous use is limited per day): not asked again this run
OPENVERSE_LONG_WAIT = 600  # seconds: a throttle longer than this is the daily limit, a shorter one is a burst that passes


OPENVERSE_TOKEN_URL = "https://api.openverse.org/v1/auth_tokens/token/"
_TOKEN = {"value": None, "until": 0.0, "failed": False}
_TOKEN_LOCK = threading.Lock()


class _Off(Exception):
    """Openverse is off for this run (its saved answers are still used)."""


def _openverse_auth(client: httpx.Client) -> dict:
    """The Authorization header for Openverse when OPENVERSE_CLIENT_ID/SECRET are set (a 12 h token, renewed before it runs
    out); {} (anonymous) without them or when sign-in fails (said once). The token is never printed."""
    cid, secret = os.environ.get("OPENVERSE_CLIENT_ID"), os.environ.get("OPENVERSE_CLIENT_SECRET")
    if not (cid and secret):
        return {}
    with _TOKEN_LOCK:
        if _TOKEN["value"] is None or time.time() >= _TOKEN["until"]:
            try:
                r = client.post(OPENVERSE_TOKEN_URL, data={"grant_type": "client_credentials", "client_id": cid, "client_secret": secret},
                                headers={"User-Agent": AGENT})
                r.raise_for_status()
                d = r.json()
                _TOKEN.update(value=d["access_token"], until=time.time() + float(d.get("expires_in", 3600)) - 600)
            except ERRORS as e:
                _TOKEN.update(value=None, until=time.time() + 300)  # anonymous for 5 min, then sign in again
                if not _TOKEN["failed"]:
                    _TOKEN["failed"] = True
                    calllog.degrade("photo_search", f"Openverse sign-in failed ({type(e).__name__}); searching anonymously (lower limit)")
                return {}
        return {"Authorization": f"Bearer {_TOKEN['value']}"}


def openverse_search(query: str, cache_dir: Path, client: httpx.Client) -> list[dict]:
    query = query.strip()[:120]
    if not query:
        return []

    def fetch():
        if OPENVERSE_OFF.is_set():
            raise _Off
        return _get(client, "https://api.openverse.org/v1/images/", headers=_openverse_auth(client), params={
            "q": query, "license_type": "commercial,modification", "page_size": 20,
        }).json()["results"]

    try:
        data = _cached("openverse", query, cache_dir, fetch)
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
    except _Off:
        return []
    except ERRORS as e:
        response = getattr(e, "response", None)
        wait = re.search(r"available in (\d+) seconds", getattr(response, "text", "") or "")
        if getattr(response, "status_code", None) == 429 and wait and int(wait.group(1)) > OPENVERSE_LONG_WAIT and not OPENVERSE_OFF.is_set():
            OPENVERSE_OFF.set()
            calllog.degrade("photo_search", f"Openverse throttled this machine ({response.text[:160]}); not asked again this run")
        else:
            calllog.source_error("openverse")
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
        calllog.source_error("pixabay photos")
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
        calllog.source_error("pexels photos")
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
        calllog.source_error("met museum")
        return []


# --- video: Internet Archive and Wikimedia Commons, commercial licences only ---

MAX_VIDEO_BYTES = 60_000_000  # a larger file is never downloaded: Internet Archive items can be hours long
IA_LOOKUPS = 6  # items whose file list is read per search
VIDEO_ITEMS = 12  # Commons files asked for per search
_IA_LICENCE = re.compile(
    r"creativecommons\.org/(?:publicdomain/(mark|zero)|licenses/(by|by-sa|publicdomain))(?:/([\d.]+))?(?:/[a-z]{2})?"
    r"(?:/(?:deed\.[a-z]{2}(?:[-_][a-z]+)?|legalcode))?/?$", re.IGNORECASE,
)


def archive_licence(url: str) -> str | None:
    """The credit name of an Internet Archive licence link when it allows commercial use, else None (NC, ND and unknown links are refused)."""
    m = _IA_LICENCE.search((url or "").strip())
    if not m:
        return None
    if m.group(1):
        return "Public domain" if m.group(1).lower() == "mark" else "CC0"
    kind = m.group(2).lower()
    return "Public domain" if kind == "publicdomain" else f"CC {kind.upper()} {m.group(3) or ''}".strip()


def _first(value) -> str:
    return _text(str(value[0] if isinstance(value, list) and value else value or ""))


def _ia_fetch(client: httpx.Client, query: str) -> list[dict]:
    words = " ".join(re.sub(r"[^\w\s]", " ", query).lower().split())
    docs = _get(client, "https://archive.org/advancedsearch.php", params={
        "q": f"({words}) AND mediatype:movies AND (licenseurl:*publicdomain* OR licenseurl:*licenses\\/by\\/* OR licenseurl:*licenses\\/by-sa\\/*)",
        "fl[]": ["identifier", "title", "licenseurl", "creator"], "rows": IA_LOOKUPS, "output": "json",
    }).json()["response"]["docs"]
    items = []
    for doc in docs[:IA_LOOKUPS]:
        if not archive_licence(_first(doc.get("licenseurl"))):
            continue
        meta = _get(client, f"https://archive.org/metadata/{quote(doc['identifier'])}").json()
        about = meta.get("metadata", {})
        items.append({
            "id": doc["identifier"], "title": _first(doc.get("title")), "creator": _first(doc.get("creator")),
            "licenseurl": _first(doc.get("licenseurl")), "subject": _first(about.get("subject")),
            "description": _first(about.get("description"))[:300],
            "files": [{k: f.get(k) for k in ("name", "format", "size", "length")} for f in meta.get("files", [])
                      if str(f.get("name", "")).lower().endswith(".mp4")],
        })
    return items


def _seconds(value) -> float:
    """Internet Archive lengths come as seconds ("42.5") or clock text ("01:02:03", "02:03"); ValueError when unreadable."""
    parts = str(value or 0).strip().split(":")
    if len(parts) > 3:
        raise ValueError(f"unreadable length {value!r}")
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    return total


def internet_archive_video_search(query: str, cache_dir: Path, client: httpx.Client) -> list[Candidate]:
    """Internet Archive films with a commercial licence and an mp4 under MAX_VIDEO_BYTES, as video candidates."""
    query = query.strip()[:120]
    if not query:
        return []
    try:
        found = []
        for item in _cached("archive_video", query, cache_dir, lambda: _ia_fetch(client, query)):
            licence = archive_licence(item.get("licenseurl", ""))
            small = [f for f in item["files"] if 0 < int(f.get("size") or 0) <= MAX_VIDEO_BYTES]
            if not licence or not small:
                continue
            best = max(small, key=lambda f: int(f["size"]))  # the sharpest copy that is still small enough
            try:
                seconds = _seconds(best.get("length"))
            except ValueError:
                continue  # this item's length cannot be read: skip it, keep the others
            found.append(Candidate(
                f"archive_{hashlib.sha1(item['id'].encode('utf-8')).hexdigest()[:16]}.mp4",
                _words(f"{item['title']} {item['subject']} {item['description']}"), seconds,
                f"https://archive.org/download/{quote(item['id'])}/{quote(best['name'])}",
                f"https://archive.org/details/{quote(item['id'])}",
                f"{item['creator'] or 'unknown'} ({licence}, Internet Archive)",
                f"https://archive.org/services/img/{quote(item['id'])}",
            ))
        return found
    except ERRORS:
        calllog.source_error("internet archive video")
        return []


def _commons_file(info: dict, seconds: float) -> tuple | None:
    """The sharpest copy of a Commons video that is at most 1280 px wide and MAX_VIDEO_BYTES (derivatives are estimated from their bitrate)."""
    options = [(d["width"], d["src"], d["bandwidth"] / 8 * seconds) for d in info.get("derivatives") or []
               if d.get("src") and 0 < d.get("width", 0) <= 1280 and d.get("bandwidth", 0) > 0]  # -1: size unknown
    options.append((info.get("width", 0), info["url"], float(info.get("size", 0))))
    fits = [o for o in options if o[0] > 0 and o[2] <= MAX_VIDEO_BYTES]
    return max([o for o in fits if o[0] <= 1280] or fits, key=lambda o: o[0]) if fits else None


def commons_video_search(query: str, cache_dir: Path, client: httpx.Client) -> list[Candidate]:
    """Wikimedia Commons videos with a commercial licence, as video candidates (a smaller transcode when the original is large)."""
    query = query.strip()[:120]
    if not query:
        return []

    def fetch():
        r = research_get(client, COMMONS_API, params={
            "action": "query", "format": "json", "generator": "search", "gsrsearch": f"{query} filetype:video",
            "gsrnamespace": 6, "gsrlimit": VIDEO_ITEMS, "prop": "videoinfo", "viprop": "url|size|mime|extmetadata|derivatives", "viurlwidth": 320,
        })
        return sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))

    try:
        found = []
        for page in _cached("commons_video", query, cache_dir, fetch):
            info = page["videoinfo"][0]
            meta = info.get("extmetadata", {})
            licence = meta.get("License", {}).get("value", "")
            seconds = float(info.get("duration") or 0)
            if not str(info.get("mime", "")).startswith("video/") or seconds <= 0 or not allowed_licence(licence):
                continue
            best = _commons_file(info, seconds)
            if best is None:
                continue
            title = page["title"].removeprefix("File:")
            about = " ".join([title, _text(meta.get("ObjectName", {}).get("value", "")),
                              _text(meta.get("ImageDescription", {}).get("value", ""))[:300]])
            suffix = Path(urlparse(best[1]).path).suffix or ".webm"
            found.append(Candidate(
                f"commons_video_{hashlib.sha1(page['title'].encode('utf-8')).hexdigest()[:16]}{suffix}",
                _words(about), seconds, best[1],
                f"https://commons.wikimedia.org/?curid={page['pageid']}" if "pageid" in page else info.get("descriptionurl", ""),
                f"{_text(meta.get('Artist', {}).get('value', '')) or 'unknown'} "
                f"({meta.get('LicenseShortName', {}).get('value', licence)}, Wikimedia Commons)",
                info.get("thumburl") or "",  # a still of the video, so the picture check can judge it
                int(info.get("width") or 0), int(info.get("height") or 0),
            ))
        return found
    except ERRORS:
        calllog.source_error("wikimedia commons video")
        return []


ARCHIVE_SEARCHES = 12  # distinct searches one run may make for archive video: it fills only a few shots, so the rest of the run costs nothing
ARCHIVE_VIDEOS = 6  # archive clips one run may use


def archive_video_finder(cache_dir: Path, client: httpx.Client, searches: int = ARCHIVE_SEARCHES, clips: int = ARCHIVE_VIDEOS):
    """find(query, words, used) -> an Internet Archive or Commons video clip (commercial licence, credited), or None.

    At most `searches` different queries and `clips` clips per finder.
    """
    asked: set[str] = set()
    returned: set[str] = set()

    def find(query, words=frozenset(), used=frozenset(), tall=None, avoid=(), fits=None) -> Clip | None:
        if len(returned & set(used)) >= clips or (query not in asked and len(asked) >= searches):
            return None
        asked.add(query)
        found = [*internet_archive_video_search(query, cache_dir, client), *commons_video_search(query, cache_dir, client)]
        clip = pick_clip(found, set(words), set(used), cache_dir, client, min_overlap=1, describe=query, tall=tall, avoid=tuple(avoid), fits=fits)
        if clip is not None:
            returned.add(clip.path.name)
        return clip

    return find
