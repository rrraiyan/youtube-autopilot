from pathlib import Path

import httpx

from autopilot.models import Clip

SEARCH_URL = "https://api.pexels.com/videos/search"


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
                part = path.with_name(path.name + ".part")
                part.write_bytes(d.content)
                part.replace(path)
            return Clip(path, page_url=video["url"], author=video["user"]["name"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        return None
    return None
