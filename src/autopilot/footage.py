import hashlib
import json
import re
import subprocess
import time
import threading
from dataclasses import dataclass
from pathlib import Path

import httpx

from autopilot import calllog, relevance
from autopilot.checks import ffmpeg_exe
from autopilot.models import Clip
from autopilot.research import get

SEARCH_URL = "https://api.pexels.com/videos/search"
PIXABAY_URL = "https://pixabay.com/api/videos/"
PIXABAY_CACHE_SECONDS = 24 * 3600


def find_clip(query: str, min_seconds: float, cache_dir: Path, api_key: str, client: httpx.Client) -> Clip | None:
    try:
        r = client.get(
            SEARCH_URL,
            params={"query": query, "orientation": "landscape", "per_page": 5},
            headers={"Authorization": api_key},
        )
        r.raise_for_status()
        needed = min(min_seconds, 5)
        for video in r.json()["videos"]:
            if video["duration"] < needed:
                continue
            files = [
                f for f in video["video_files"]
                if (f["width"] or 0) <= 1920 and f["file_type"] == "video/mp4"
            ]
            if not files:
                continue
            best = max(files, key=lambda f: f["width"] or 0)
            path = cache_dir / f"pexels_{video['id']}.mp4"
            if not path.exists():
                d = client.get(best["link"])
                d.raise_for_status()
                cache_dir.mkdir(parents=True, exist_ok=True)
                part = path.with_name(path.name + f".{threading.get_ident()}.part")
                part.write_bytes(d.content)
                part.replace(path)
            return Clip(path, page_url=video["url"], author=video["user"]["name"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None
    return None


def find_clip_pixabay(query: str, min_seconds: float, cache_dir: Path, api_key: str, client: httpx.Client) -> Clip | None:
    # The key is in the request URL, so nothing here may raise or print the URL or error text.
    query = query[:100]
    search = cache_dir / f"pixabay_search_{hashlib.sha1(query.encode('utf-8')).hexdigest()}.json"
    try:
        if search.exists() and time.time() - search.stat().st_mtime < PIXABAY_CACHE_SECONDS:
            data = json.loads(search.read_text(encoding="utf-8"))
        else:
            r = client.get(PIXABAY_URL, params={"key": api_key, "q": query, "per_page": 5, "safesearch": "true"})
            r.raise_for_status()
            data = r.json()
            cache_dir.mkdir(parents=True, exist_ok=True)
            _part = search.with_name(search.name + f".{threading.get_ident()}.part")
            _part.write_text(json.dumps(data), encoding="utf-8")
            _part.replace(search)
        needed = min(min_seconds, 5)
        for hit in data["hits"]:
            if hit["duration"] < needed:
                continue
            files = [
                f for f in hit["videos"].values()
                if f["url"] and (f["width"] or 0) <= 1920
            ]
            if not files:
                continue
            best = max(files, key=lambda f: f["width"] or 0)
            path = cache_dir / f"pixabay_{hit['id']}.mp4"
            if not path.exists():
                d = client.get(best["url"])
                d.raise_for_status()
                cache_dir.mkdir(parents=True, exist_ok=True)
                part = path.with_name(path.name + f".{threading.get_ident()}.part")
                part.write_bytes(d.content)
                part.replace(path)
            return Clip(path, page_url=hit["pageURL"], author=hit["user"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OSError):
        return None
    return None


# --- Several clips per section, matched by tags, never repeated (quality plan, Step 1) ---

SEARCH_PAGE = 20
MAX_WIDTH = 1920


@dataclass
class Candidate:
    key: str  # file name in the cache, e.g. pixabay_23544.mp4
    tags: set[str]
    seconds: float
    url: str
    page_url: str
    author: str
    preview: str = ""  # a small picture of the clip, for the relevance check
    width: int = 0  # 0 = unknown
    height: int = 0


def shape_rank(width, height, tall: bool | None) -> int:
    """0 when the picture's shape matches the frame (tall: height > width; wide: width >= height), 1 when unknown or the frame is
    not asked for, 2 when it does not match."""
    if tall is None or not width or not height:
        return 1
    return 0 if (height > width) == bool(tall) else 2


GREEN_SHARE = 0.25  # a clip with this share of flat chroma green in a sampled frame is a green-screen clip
_green_verdicts: dict[str, bool] = {}


def _green_frame(path: Path, at: float) -> bool | None:
    """Whether the frame at `at` seconds is mostly chroma green; None when no frame could be read."""
    try:
        r = subprocess.run(
            [ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(path),
             "-frames:v", "1", "-vf", "scale=16:9", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    data = r.stdout
    if len(data) < 16 * 9 * 3:
        return None
    px = [data[i:i + 3] for i in range(0, 16 * 9 * 3, 3)]
    return sum(1 for p in px if p[1] > 150 and p[0] < 110 and p[2] < 110) / len(px) >= GREEN_SHARE


def is_green_screen(path: Path, seconds: float = 0.0) -> bool:
    """Whether a video clip is (partly) a raw green-screen clip: any of a few sampled frames is mostly chroma green. Cached per file."""
    key = str(path)
    if key not in _green_verdicts:
        times = [0.3] + ([seconds / 2] if seconds > 1 else []) + ([max(seconds - 0.5, 0.3)] if seconds > 2 else [])
        _green_verdicts[key] = any(_green_frame(path, t) for t in times)
    return _green_verdicts[key]


DARK_LUMA, DARK_LIT_MIN = 40, 0.5  # as qa: a frame with under 0.5% of pixels brighter than 40 (0-255) reads as a black screen
_dark_verdicts: dict[str, bool] = {}


def _dark_frame(path: Path, at: float) -> bool | None:
    """Whether the frame at `at` seconds reads as black (a fade from black, a night shot with nothing lit); None when no frame
    could be read."""
    try:
        r = subprocess.run(
            [ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", str(path),
             "-frames:v", "1", "-vf", "scale=160:-2", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
            capture_output=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    data = r.stdout
    if r.returncode or len(data) < 160 * 40:
        return None
    return 100.0 * sum(1 for v in data if v > DARK_LUMA) / len(data) < DARK_LIT_MIN


def is_dark_clip(path: Path, seconds: float = 0.0) -> bool:
    """Whether a video clip shows a black screen in any of five sampled frames, so a viewer would see a black gap wherever the
    shot starts in it (stock space and night clips often fade in or out through black). Unreadable clips are not called dark;
    the final quality check still looks at every frame. Cached per file."""
    key = str(path)
    if key not in _dark_verdicts:
        times = [0.3] + ([seconds * f for f in (0.25, 0.5, 0.75)] if seconds > 2 else []) + ([max(seconds - 0.5, 0.3)] if seconds > 2 else [])
        _dark_verdicts[key] = any(_dark_frame(path, t) for t in times)
    return _dark_verdicts[key]


def _words(text: str) -> set[str]:
    """Lower-case words of 3+ letters, plurals made singular, so "ships" matches "ship"."""
    words = set()
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) > 2:
            words.add(w)
    return words


def _pixabay_preview(hit: dict, best: dict) -> str:
    sizes = hit.get("videos", {})
    for name in ("tiny", "small", "medium", "large"):  # the smallest picture offered
        if sizes.get(name, {}).get("thumbnail"):
            return sizes[name]["thumbnail"]
    return f"https://i.vimeocdn.com/video/{hit['picture_id']}_295x166.jpg" if hit.get("picture_id") else ""


def pixabay_candidates(query: str, cache_dir: Path, api_key: str, client: httpx.Client) -> list[Candidate]:
    # The key is in the request URL, so nothing here may raise or print the URL or error text.
    query = query[:100]
    digest = hashlib.sha1(f"{query}|{SEARCH_PAGE}".encode("utf-8")).hexdigest()
    search = cache_dir / f"pixabay_search_{digest}.json"
    try:
        if search.exists() and time.time() - search.stat().st_mtime < PIXABAY_CACHE_SECONDS:
            data = json.loads(search.read_text(encoding="utf-8"))
        else:
            r = client.get(
                PIXABAY_URL, params={"key": api_key, "q": query, "per_page": SEARCH_PAGE, "safesearch": "true"}
            )
            r.raise_for_status()
            data = r.json()
            cache_dir.mkdir(parents=True, exist_ok=True)
            _part = search.with_name(search.name + f".{threading.get_ident()}.part")
            _part.write_text(json.dumps(data), encoding="utf-8")
            _part.replace(search)
        found = []
        for hit in data["hits"]:
            if hit.get("isAiGenerated") or hit.get("isLowQuality"):
                continue  # real footage only; AI clips add to the "inauthentic" risk
            files = [f for f in hit["videos"].values() if f.get("url") and 0 < (f.get("width") or 0) <= MAX_WIDTH]
            if not files:
                continue
            best = max(files, key=lambda f: f["width"])
            found.append(Candidate(
                f"pixabay_{hit['id']}.mp4", _words(hit.get("tags", "")), float(hit["duration"]),
                best["url"], hit["pageURL"], hit["user"], _pixabay_preview(hit, best),
                int(best["width"]), int(best.get("height") or 0),
            ))
        return found
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError, OSError):
        calllog.source_error("pixabay video")
        return []


def pexels_candidates(
    query: str, cache_dir: Path, api_key: str, client: httpx.Client, tall: bool | None = None,
) -> list[Candidate]:
    try:
        r = client.get(
            SEARCH_URL,
            params={"query": query, "orientation": "portrait" if tall else "landscape", "per_page": SEARCH_PAGE},
            headers={"Authorization": api_key},
        )
        r.raise_for_status()
        found = []
        for video in r.json()["videos"]:
            files = [
                f for f in video["video_files"]
                if 0 < (f["width"] or 0) <= MAX_WIDTH and f["file_type"] == "video/mp4"
            ]
            if not files:
                continue
            best = max(files, key=lambda f: f["width"])
            found.append(Candidate(
                f"pexels_{video['id']}.mp4", _words(video["url"]), float(video["duration"]),
                best["link"], video["url"], video["user"]["name"], video.get("image") or "",
                int(best["width"]), int(best.get("height") or 0),
            ))
        return found
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        calllog.source_error("pexels video")
        return []


def pick_clip(
    candidates: list[Candidate], words: set[str], exclude: set[str], cache_dir: Path, client: httpx.Client,
    min_seconds: float = 5, min_overlap: int = 0, describe: str = "", tall: bool | None = None, avoid: tuple = (),
    fits=None,
) -> Clip | None:
    """Best-matching clip not used yet in this video: most shared words, then search order. With `fits`, only among clips whose
    tags it accepts.

    With min_overlap, a clip must share at least that many words with what is being said, so an
    unrelated clip is never chosen just because the search returned it.

    With describe (the shot's picture description), the preview of every clip that passes is scored against it:
    clips below relevance.MIN_RELEVANCE are dropped and the best score goes first. Nothing changes when scoring is unavailable.

    With avoid (things the description's words could wrongly bring up), a clip whose preview scores higher for any of them than for
    the description is dropped too.

    With tall (True: 9:16 frame, False: 16:9), clips of that shape go first, unknown shapes next, the other shape last (still used
    when nothing else passes). Relevance order is kept within each group. Raw green-screen clips are never returned.
    """
    words = _words(" ".join(words))
    fresh = [
        c for c in candidates
        if c.key not in exclude and c.seconds >= min_seconds and len(c.tags & words) >= min_overlap and (fits is None or fits(c.tags))
    ]
    ranked = sorted(fresh, key=lambda c: -len(c.tags & words))  # stable: ties keep the site's order
    if describe and ranked:
        gated = relevance.gate(describe, ranked, lambda c: c.preview, cache_dir, client, **({"avoid": avoid} if avoid else {}))
        ranked = ranked if gated is None else gated
    if tall is not None:
        ranked = sorted(ranked, key=lambda c: shape_rank(c.width, c.height, tall))  # stable
    for c in ranked:
        path = cache_dir / c.key
        try:
            if not path.exists():
                d = get(client, c.url)  # Wikimedia needs its contact agent; a 429 waits and tries again
                cache_dir.mkdir(parents=True, exist_ok=True)
                part = path.with_name(path.name + f".{threading.get_ident()}.part")
                part.write_bytes(d.content)
                part.replace(path)
            if is_green_screen(path, c.seconds) or is_dark_clip(path, c.seconds):
                continue
            return Clip(path, page_url=c.page_url, author=c.author, seconds=c.seconds, tags=frozenset(c.tags))
        except (httpx.HTTPError, OSError):
            continue
    return None
