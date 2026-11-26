"""Hook mining: what recently performed on YouTube for a profile's topics, as title examples for the writer.

    python -m autopilot.hooks --profile history

Needs YOUTUBE_API_KEY. Costs at most MAX_SEARCHES x 100 quota units (the free daily quota is 10,000) plus a few
units to read view counts. Writes profiles/<name>/examples/top_titles.txt; Profile.brief() shows it to the writer.
"""
import argparse
import html
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx

from autopilot.profile import PROFILES, TITLES_FILE, load_profile

API = "https://www.googleapis.com/youtube/v3"
MAX_SEARCHES = 3  # search.list costs 100 units a call
KEEP = 40
DAYS = 90


def _get(client: httpx.Client, key: str, endpoint: str, params: dict) -> dict:
    try:
        r = client.get(f"{API}/{endpoint}", params=params, headers={"x-goog-api-key": key})  # the key stays out of the URL
    except httpx.HTTPError as e:
        raise RuntimeError(f"YouTube {endpoint}: request failed ({type(e).__name__})") from None
    if r.status_code != 200:
        raise RuntimeError(f"YouTube {endpoint}: HTTP {r.status_code}")
    return r.json()


def mine(queries: list[str], regions: list[str], client: httpx.Client, key: str, now: datetime | None = None) -> list[tuple[int, str]]:
    """The KEEP most viewed (views, title) pairs of the last DAYS days: one search per region (the first MAX_SEARCHES),
    each for all the queries at once (OR), then one view-count lookup per 50 videos."""
    since = ((now or datetime.now(timezone.utc)) - timedelta(days=DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: dict[str, str] = {}
    for region in regions[:MAX_SEARCHES]:
        found = _get(client, key, "search", {
            "part": "snippet", "type": "video", "order": "viewCount", "maxResults": 50, "publishedAfter": since,
            "regionCode": region, "q": " | ".join(queries),
        })
        for item in found.get("items", []):
            ids[item["id"]["videoId"]] = " ".join(html.unescape(item["snippet"]["title"]).split())  # the API sends &amp; and &#39;
    views: dict[str, int] = {}
    listed = list(ids)
    for i in range(0, len(listed), 50):
        found = _get(client, key, "videos", {"part": "statistics", "id": ",".join(listed[i : i + 50])})
        for item in found.get("items", []):
            views[item["id"]] = int(item.get("statistics", {}).get("viewCount", 0))
    ranked = sorted(((views.get(v, 0), t) for v, t in ids.items()), reverse=True)
    seen, top = set(), []
    for count, title in ranked:  # the same title posted twice counts once
        if title.casefold() not in seen:
            seen.add(title.casefold())
            top.append((count, title))
    return top[:KEEP]


def main(argv: list[str] | None = None, client: httpx.Client | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot.hooks", description="Save the recently most viewed YouTube titles for a profile.")
    parser.add_argument("--profile", required=True, help="profile folder under profiles/, e.g. history")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a title may hold emoji the console cannot show
    profile = load_profile(args.profile)
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        print("Missing environment variable: YOUTUBE_API_KEY", file=sys.stderr)
        return 2
    if not profile.queries:
        print(f"Profile {args.profile} has no [listen] queries in profile.toml", file=sys.stderr)
        return 2
    try:
        if client is None:
            with httpx.Client(timeout=30) as c:
                top = mine(profile.queries, profile.regions, c, key)
        else:
            top = mine(profile.queries, profile.regions, client, key)
    except RuntimeError as e:
        print(f"Hook mining failed: {e}", file=sys.stderr)
        return 1
    if not top:
        print("No titles found; the file was left as it was.", file=sys.stderr)
        return 1
    out = PROFILES / args.profile / "examples" / TITLES_FILE
    out.parent.mkdir(exist_ok=True)
    out.write_text("".join(f"{views:,} | {title}\n" for views, title in top), encoding="utf-8")
    print(f"Wrote {len(top)} titles to {out}")
    for views, title in top[:5]:
        print(f"{views:,} | {title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
