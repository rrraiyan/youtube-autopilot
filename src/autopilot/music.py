"""Background music for a video, found the same way on a PC and in the cloud. Never fails a run: no track means no music.

Order (the first that gives a track wins):
1. The owner's own folder: music/<profile>/ (or AUTOPILOT_MUSIC/<profile>/) on the machine that renders.
2. The team's shared library in the project's Cloudflare R2 bucket: library/music/<profile>/ (autopilot.library), when the
   S3_* settings are there.
3. Free-licence music on the web: Openverse's audio search (Jamendo, ccMixter, Freesound, Wikimedia), CC0 or CC BY only
   (no NC: the channel may earn money; no ND/SA: the video is a new work), 90 s or longer, searched with the profile's
   [music] mood words. The credit line goes into the video description.

The same video always gets the same track (the choice is seeded by the video's slug), so a re-render keeps it.
"""
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import httpx

from autopilot import calllog, library
from autopilot.archives import AGENT, ERRORS, _openverse_auth

TYPES = (".mp3", ".wav", ".m4a", ".ogg", ".flac")
OPENVERSE_AUDIO = "https://api.openverse.org/v1/audio/"
LICENCES = "cc0,by"  # commercial use and changes allowed, no share-alike
MIN_SECONDS = 90
MAX_BYTES = 40_000_000
DEFAULT_MOOD = "cinematic ambient documentary background"


@dataclass
class Track:
    path: Path
    credit: str = ""  # e.g. '"Deep Space" by Ann Smith (CC BY 4.0), https://...'; "" for the owner's own tracks


def _pick(items: list, seed: str):
    return items[int(hashlib.sha1(seed.encode("utf-8")).hexdigest(), 16) % len(items)] if items else None


def local_track(folder: Path, seed: str) -> Track | None:
    tracks = sorted(p for p in folder.glob("*") if p.suffix.lower() in TYPES) if folder.is_dir() else []
    pick = _pick(tracks, seed)
    return Track(pick) if pick else None


def library_track(profile: str, seed: str, cache_dir: Path, env=None, run=None) -> Track | None:
    """A track from the team's R2 library (library/music/<profile>/), when it is set up."""
    folder = library.fetch("music", profile, cache_dir / "library" / "music" / profile, env, run)
    return local_track(folder, seed) if folder else None


def _credit(item: dict) -> str:
    licence = f"CC {str(item.get('license', '')).upper()} {item.get('license_version') or ''}".strip().replace("CC CC0", "CC0")
    page = item.get("foreign_landing_url") or item.get("detail_url") or ""
    return f"\"{item.get('title') or 'Untitled'}\" by {item.get('creator') or 'unknown'} ({licence}){', ' + page if page else ''}"


FALLBACK_MOODS = ("ambient", "cinematic", "piano", "documentary")  # plain words that always have free tracks on Openverse


def _search(client: httpx.Client, query: str, cache_dir: Path) -> list:
    saved = cache_dir / "music" / f"openverse_{hashlib.sha1(query.encode('utf-8')).hexdigest()[:16]}.json"
    if saved.exists():
        return json.loads(saved.read_text(encoding="utf-8"))
    r = client.get(OPENVERSE_AUDIO, params={"q": query, "license": LICENCES, "category": "music", "page_size": 20,
                                            "mature": "false"},
                   headers={"User-Agent": AGENT, **_openverse_auth(client)}, timeout=30)
    r.raise_for_status()
    results = r.json().get("results", [])
    if results:  # an empty answer is not cached, so the next run asks again
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(results), encoding="utf-8")
    return results


def _fits(results: list) -> list:
    fit = [i for i in results if str(i.get("license", "")).lower() in ("cc0", "by") and i.get("url")
           and (i.get("duration") or 0) >= MIN_SECONDS * 1000 and (i.get("filesize") or 0) <= MAX_BYTES]
    return sorted(fit, key=lambda i: str(i.get("id")))


def _download(client: httpx.Client, item: dict, cache_dir: Path) -> Track | None:
    suffix = "." + (item.get("filetype") or Path(item["url"]).suffix.lstrip(".") or "mp3").lower()
    path = cache_dir / "music" / f"openverse_{hashlib.sha1(str(item['id']).encode()).hexdigest()[:16]}{suffix if suffix in TYPES else '.mp3'}"
    if not path.exists():
        got = client.get(item["url"], headers={"User-Agent": AGENT}, timeout=120, follow_redirects=True)
        got.raise_for_status()
        if len(got.content) < 50_000:  # an error page, not a song
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(got.content)
    credit = _credit(item)
    path.with_name(path.name + ".credit").write_text(credit, encoding="utf-8")  # the pipeline puts it in the description
    return Track(path, credit)


def web_track(client: httpx.Client, mood: str, seed: str, cache_dir: Path) -> Track | None:
    """A CC0 / CC BY music track from Openverse, downloaded once and cached. The profile's mood words are tried first, then
    plainer words (a long mood phrase can match nothing); what each search found goes into the note when none works."""
    first = " ".join((mood or DEFAULT_MOOD).split())[:120]
    tried = []
    for query in dict.fromkeys([first, *FALLBACK_MOODS]):
        try:
            results = _search(client, query, cache_dir)
        except ERRORS as e:
            tried.append(f"'{query}': search failed ({type(e).__name__})")
            continue
        fit, failed = _fits(results), 0
        for item in [_pick(fit, seed)] + fit if fit else []:  # the seeded one first, then any that downloads
            try:
                track = _download(client, item, cache_dir)
            except ERRORS:
                track = None
            if track:
                return track
            failed += 1
        tried.append(f"'{query}': {len(results)} found, {len(fit)} free and long enough, {failed} failed to download")
    calllog.degrade("music", "free-licence music search found no usable track (" + "; ".join(tried) + ")")
    return None


def find_track(profile: str | None, mood: str, seed: str, cache_dir: Path, client: httpx.Client | None = None,
               env=None, local_root: Path | None = None) -> Track | None:
    """The video's music: the owner's folder, then the team's R2 library, then free-licence music from the web; None with a
    note when there is none (the video then has no music)."""
    env = os.environ if env is None else env
    name = profile or "default"
    if local_root is not None:
        found = local_track(local_root / name, seed)
        if found:
            return found
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        found = library_track(name, seed, cache_dir, env) or web_track(client, mood, seed, cache_dir)
    finally:
        if own:
            client.close()
    if found is None:
        calllog.degrade("music", "no music track found (own folder, shared library and free-licence search); the video has no music")
    return found
