"""Real photos of named places, things and people, from Wikimedia Commons.

Only files whose licence allows reuse in a monetised video: public domain, CC0, CC BY (credit required) and
CC BY-SA (share-alike may oblige the video to carry the same licence; see the README). Non-commercial (NC) and
no-derivatives (ND) files are skipped. Every chosen file keeps its author, licence and page for the credits.
"""
import hashlib
import html
import json
import re
import time
import threading
from pathlib import Path

import httpx

from autopilot import calllog, relevance
from autopilot.footage import shape_rank
from autopilot.models import Clip
from autopilot.research import get

API = "https://commons.wikimedia.org/w/api.php"
CACHE_SECONDS = 7 * 24 * 3600
MIN_WIDTH = 1000  # smaller photos look blurred on a 1080p frame
THUMB_WIDTH = 1920  # the width asked of the API for the full-size file
STILL_SECONDS = 1e9  # a photo can be shown for any length, but only once per video


def allowed_licence(code: str) -> bool:
    code = code.lower().strip()
    if code in ("pd", "cc0", "public domain") or code.startswith("pd-") or code.startswith("cc0"):
        return True
    if code.startswith("cc-by"):
        parts = code.split("-")
        return not {"nc", "nd"} & set(parts)  # share-alike (sa) is allowed, with a README warning
    return False


def _text(value: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value or "")).split())


JUNK = frozenset({"jpg", "jpeg", "png", "file", "panoramio", "img", "dsc", "image", "photo", "the", "and", "with"})


def _words(text: str) -> set[str]:
    words = set()
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) > 2 and w not in JUNK:
            words.add(w)
    return words


def _small(thumb_url: str) -> str:
    """The 330 px version of a Commons thumbnail link (the link names its width); the link itself when it has none."""
    return thumb_url.replace(f"/{THUMB_WIDTH}px-", "/330px-") if f"/{THUMB_WIDTH}px-" in thumb_url else thumb_url


def search(query: str, cache_dir: Path, client: httpx.Client) -> list[dict]:
    """Photos for a query, as plain records; [] on any network or format problem."""
    query = query.strip()[:120]
    if not query:
        return []
    cached = cache_dir / f"commons_search_{hashlib.sha1(query.encode('utf-8')).hexdigest()}.json"
    try:
        if cached.exists() and time.time() - cached.stat().st_mtime < CACHE_SECONDS:
            pages = json.loads(cached.read_text(encoding="utf-8"))
        else:
            r = get(client, API, params={
                "action": "query", "format": "json", "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": 40,
                "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": THUMB_WIDTH,
                "iiextmetadatafilter": "License|LicenseShortName|Artist|ImageDescription|ObjectName",
            })
            r.raise_for_status()
            pages = sorted(r.json().get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
            cache_dir.mkdir(parents=True, exist_ok=True)
            _part = cached.with_name(cached.name + f".{threading.get_ident()}.part")
            _part.write_text(json.dumps(pages), encoding="utf-8")
            _part.replace(cached)
        found = []
        for page in pages:
            info = page["imageinfo"][0]
            meta = info.get("extmetadata", {})
            licence = meta.get("License", {}).get("value", "")
            if info.get("mime") not in ("image/jpeg", "image/png") or info.get("width", 0) < MIN_WIDTH:
                continue
            if not allowed_licence(licence):
                continue
            title = page["title"].removeprefix("File:")
            about = " ".join([title, _text(meta.get("ObjectName", {}).get("value", "")),
                              _text(meta.get("ImageDescription", {}).get("value", ""))[:500]])
            found.append({
                "key": f"commons_{hashlib.sha1(page['title'].encode('utf-8')).hexdigest()[:16]}.jpg",
                "url": info.get("thumburl") or info["url"],
                # the short form of the file's page link keeps the credits short
                "page_url": f"https://commons.wikimedia.org/?curid={page['pageid']}" if "pageid" in page
                else info.get("descriptionurl", ""),
                "author": _text(meta.get("Artist", {}).get("value", "")) or "unknown",
                "licence": meta.get("LicenseShortName", {}).get("value", licence),
                "words": _words(about),
                "title_words": _words(title),
                "preview": _small(info.get("thumburl") or ""),
                "width": info.get("thumbwidth") or info["width"],
                "height": info.get("thumbheight") or info["height"],
            })
        return found
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError, OSError):
        calllog.source_error("wikimedia commons")
        return []


def pick_image(
    records: list[dict], words: set[str], exclude: set[str], cache_dir: Path, client: httpx.Client,
    min_overlap: int = 1, describe: str = "", tall: bool | None = None, avoid: tuple = (),
    fits=None,
) -> Clip | None:
    """The best-matching photo not used yet; with `fits`, only among photos whose words it accepts.

    The file's title counts most (a description may mention a place the photo does not show), so a photo
    must share a word with what is shown in its title, or min_overlap + 1 words in its description.

    With describe (the shot's picture description), the preview of every photo that passes is scored against it:
    photos below relevance.MIN_RELEVANCE are dropped and the best score goes first. Nothing changes when scoring is unavailable.

    With avoid (things the description's words could wrongly bring up), a photo whose preview scores higher for any of them than for
    the description is dropped too.

    With tall (True: 9:16 frame, False: 16:9), photos of that shape go first, unknown shapes next, the other shape last
    (still used when nothing else passes); relevance order is kept within each group.
    """
    words = _words(" ".join(words))

    def score(r):
        return len(r.get("title_words", set()) & words), len(r["words"] & words)

    fresh = [
        r for r in records
        if r["key"] not in exclude and (fits is None or fits(r["words"])) and (score(r)[0] >= min_overlap or score(r)[1] >= min_overlap + 1)
    ]
    ranked = sorted(fresh, key=lambda r: score(r), reverse=True)
    if describe and ranked:
        gated = relevance.gate(describe, ranked, lambda r: r.get("preview", ""), cache_dir, client, **({"avoid": avoid} if avoid else {}))
        ranked = ranked if gated is None else gated
    if tall is not None:
        ranked = sorted(ranked, key=lambda r: shape_rank(r.get("width", 0), r.get("height", 0), tall))  # stable
    for record in ranked:
        path = cache_dir / record["key"]
        try:
            if not path.exists():
                d = get(client, record["url"])
                d.raise_for_status()
                cache_dir.mkdir(parents=True, exist_ok=True)
                part = path.with_name(path.name + f".{threading.get_ident()}.part")
                part.write_bytes(d.content)
                part.replace(path)
            return Clip(
                path, record["page_url"], f"{record['author']} ({record['licence']}, {record.get('site', 'Wikimedia Commons')})",
                STILL_SECONDS, frozenset(record["words"]),
            )
        except (httpx.HTTPError, OSError):
            continue
    return None
