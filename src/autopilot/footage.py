import hashlib
import json
import re
import time
from collections.abc import Collection
from pathlib import Path

import httpx

from autopilot.models import Clip

SEARCH_URL = "https://api.pexels.com/videos/search"
PIXABAY_URL = "https://pixabay.com/api/videos/"
PIXABAY_CACHE_SECONDS = 24 * 3600
STOPWORDS = set("the and with for from into onto over under of off out its this that".split())


# shortcut: only a trailing "s" is stripped, so boxes/box and shipping/ship don't match; upgrade if real runs show missed matches.
def _words(text: str) -> set[str]:
    words = (w for w in re.findall(r"[a-z]+", text.lower()) if len(w) >= 3 and w not in STOPWORDS)
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words}


def _rank(query: str, hits: list[dict], text) -> list[tuple[int, dict]]:
    wanted = _words(query)
    scored = [(len(wanted & _words(text(h))), h) for h in hits]
    return sorted(scored, key=lambda pair: -pair[0])


def _choose(acceptable: list[tuple], avoid: Collection[Path]):
    # Prefer an unused clip that matches the query (score >= 1), or any unused clip
    # when nothing matches at all (score == top). A relevant repeat beats an unrelated
    # fresh clip, so fall back to the best-ranked entry even if it is already used.
    if not acceptable:
        return None
    top = acceptable[0][0]
    return next(
        (a for a in acceptable if a[1] not in avoid and (a[0] >= 1 or a[0] == top)),
        acceptable[0],
    )


def find_clip(query: str, min_seconds: float, cache_dir: Path, api_key: str, client: httpx.Client, avoid: Collection[Path] = ()) -> Clip | None:
    try:
        r = client.get(
            SEARCH_URL,
            params={"query": query, "orientation": "landscape", "per_page": 15},
            headers={"Authorization": api_key},
        )
        r.raise_for_status()
        needed = min(min_seconds, 5)
        acceptable = []
        for score, video in _rank(query, r.json()["videos"], lambda v: v["url"]):
            if video["duration"] < needed:
                continue
            files = [
                f for f in video["video_files"]
                if (f["width"] or 0) <= 1920 and f["file_type"] == "video/mp4"
            ]
            if not files:
                continue
            best = max(files, key=lambda f: f["width"] or 0)
            acceptable.append((score, cache_dir / f"pexels_{video['id']}.mp4", best, video))
        chosen = _choose(acceptable, avoid)
        if chosen:
            _, path, best, video = chosen
            if not path.exists():
                d = client.get(best["link"])
                d.raise_for_status()
                cache_dir.mkdir(parents=True, exist_ok=True)
                part = path.with_name(path.name + ".part")
                part.write_bytes(d.content)
                part.replace(path)
            return Clip(path, page_url=video["url"], author=video["user"]["name"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None
    return None


def find_clip_pixabay(query: str, min_seconds: float, cache_dir: Path, api_key: str, client: httpx.Client, avoid: Collection[Path] = ()) -> Clip | None:
    # The key is in the request URL, so nothing here may raise or print the URL or error text.
    query = query[:100]
    search = cache_dir / f"pixabay_search_{hashlib.sha1(query.encode('utf-8')).hexdigest()}.json"
    try:
        if search.exists() and time.time() - search.stat().st_mtime < PIXABAY_CACHE_SECONDS:
            data = json.loads(search.read_text(encoding="utf-8"))
        else:
            r = client.get(PIXABAY_URL, params={"key": api_key, "q": query, "per_page": 20, "safesearch": "true"})
            r.raise_for_status()
            data = r.json()
            cache_dir.mkdir(parents=True, exist_ok=True)
            search.write_text(json.dumps(data), encoding="utf-8")
        needed = min(min_seconds, 5)
        acceptable = []
        for score, hit in _rank(query, data["hits"], lambda h: h.get("tags", "")):
            if hit["duration"] < needed:
                continue
            files = [
                f for f in hit["videos"].values()
                if f["url"] and (f["width"] or 0) <= 1920
            ]
            if not files:
                continue
            best = max(files, key=lambda f: f["width"] or 0)
            acceptable.append((score, cache_dir / f"pixabay_{hit['id']}.mp4", best, hit))
        chosen = _choose(acceptable, avoid)
        if chosen:
            _, path, best, hit = chosen
            if not path.exists():
                d = client.get(best["url"])
                d.raise_for_status()
                cache_dir.mkdir(parents=True, exist_ok=True)
                part = path.with_name(path.name + ".part")
                part.write_bytes(d.content)
                part.replace(path)
            return Clip(path, page_url=hit["pageURL"], author=hit["user"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OSError):
        return None
    return None
