"""Posts approved videos to YouTube and brings their results back to the dashboard.

    python -m autopilot.youtube connect --project bangla-comedy   # once per channel: Google's own sign-in page
    python -m autopilot.youtube post                              # upload what is due, then results (the watcher runs this)

Channels can also be connected on the dashboard's YouTube channels page, any number of them; `post` then uploads for those too.

A video is uploaded up to a day early as private with its go-live time, so YouTube makes it public on time even when this PC
is off. The sign-in is kept in .youtube/<project>.json on this PC (never in git, never sent to the dashboard).
.env needs YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET.
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from autopilot.engine.comments import SignInExpired, access_token, auth
from autopilot.sitcom.dashboard import Dashboard, _setting

HOME = Path(".youtube")
# upload, and read the channel's own videos and figures: it cannot delete or edit anything
SCOPE = " ".join("https://www.googleapis.com/auth/" + s for s in ("youtube.upload", "youtube.readonly", "yt-analytics.readonly"))
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
API = "https://www.googleapis.com/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
CATEGORY = {"comedy": "23"}  # anything else: Entertainment
STATS_EVERY = 6 * 3600
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,60}")


class NotSent(Exception):
    """YouTube refused before taking the video: safe to try again later."""


class Unsure(Exception):
    """The upload broke off and YouTube may or may not have the video: a person must look before it is sent again."""


def connected() -> list[str]:
    return sorted(f.stem for f in HOME.glob("*.json") if SLUG.fullmatch(f.stem))


def from_dashboard(dash: Dashboard) -> list[str]:
    """Shows whose channel was connected on the dashboard. A channel connected on this PC keeps its own sign-in."""
    here = connected()
    return [s for s in (dash._call("/api/youtube") or {}).get("shows", []) if SLUG.fullmatch(str(s)) and s not in here]


def token(client: httpx.Client, slug: str, dash: Dashboard | None = None) -> str:
    if dash is not None and not (HOME / f"{slug}.json").exists():
        # the dashboard keeps the lasting permission and hands out an hour's access
        got = dash._call(f"/api/youtube/{slug}/pass", {}, timeout=60) or {}
        if got.get("problem"):
            raise SignInExpired()
        if not got.get("access_token"):
            raise RuntimeError("the dashboard gave no access")
        return got["access_token"]
    saved = json.loads((HOME / f"{slug}.json").read_text(encoding="utf-8"))
    return access_token(client, _setting("YOUTUBE_CLIENT_ID"), _setting("YOUTUBE_CLIENT_SECRET"), saved["refresh_token"])


def reason(r: httpx.Response) -> str:
    """YouTube's own word for a refusal (quotaExceeded, uploadLimitExceeded...); never the whole answer."""
    try:
        return str(r.json()["error"]["errors"][0]["reason"])[:60]
    except (ValueError, KeyError, IndexError, TypeError):
        return f"HTTP {r.status_code}"


def tagged(post: dict) -> tuple[str, list[str]]:
    """The description with up to three hashtags under it, and the tags."""
    tags = [t for t in str(post.get("tags") or "").split() if t]
    hashtags = " ".join("#" + t for t in tags[:3])
    text = re.sub(r"[<>]", "", str(post.get("description") or "")).strip()
    return (f"{text}\n\n{hashtags}".strip() if hashtags else text), tags


def details(post: dict) -> dict:
    description, tags = tagged(post)
    language = "bn" if post.get("language") == "bangla" else "en"
    return {
        "snippet": {"title": re.sub(r"[<>]", "", post["title"]).strip()[:100], "description": description, "tags": tags,
                    "categoryId": CATEGORY.get(post.get("genre", ""), "24"), "defaultLanguage": language, "defaultAudioLanguage": language},
        "status": {"privacyStatus": "private", "publishAt": post["slot_at"], "selfDeclaredMadeForKids": False},
    }


def video_file(post: dict) -> Path:
    """The file to send, worked out here and checked to be the cut that was approved."""
    run, n = str(post["episode"]), int(post["n"])
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", run) or run.strip(".") == "":
        raise NotSent("bad episode name")
    out = Path("out", run)
    path = out / ("episode.mp4" if n == 0 else f"short {n}.mp4")
    if not path.exists():
        raise NotSent("the video file is not on this PC")
    if n:
        try:
            made = json.loads((out / "shorts.json").read_text(encoding="utf-8"))["shorts"][n - 1].get("drawn")
        except (OSError, ValueError, KeyError, IndexError):
            made = None
        if made != post.get("stamp"):
            raise NotSent("this Short was made again after it was approved; approve the new one")
    return path


def upload(client: httpx.Client, bearer: str, path: Path, body: dict, sleep=time.sleep) -> str:
    """Sends the file and returns YouTube's id for it. A dropped connection picks up where YouTube says it stopped."""
    size = path.stat().st_size
    try:
        r = client.post(UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"}, json=body,
                        headers={"Authorization": f"Bearer {bearer}", "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    except httpx.HTTPError as e:
        raise NotSent(f"YouTube could not be reached ({type(e).__name__})") from None
    if not r.is_success or "location" not in r.headers:
        raise NotSent(f"YouTube refused: {reason(r)}")
    place, start = r.headers["location"], 0
    for wait in (5, 20, 60, 180, None):
        try:
            with path.open("rb") as f:
                f.seek(start)
                headers = {"Authorization": f"Bearer {bearer}", "Content-Type": "video/mp4", "Content-Length": str(size - start)}
                if start:
                    headers["Content-Range"] = f"bytes {start}-{size - 1}/{size}"
                r = client.put(place, content=iter(lambda: f.read(1 << 20), b""), headers=headers, timeout=600)
            if r.status_code in (200, 201):
                return r.json()["id"]
            if 400 <= r.status_code < 500 and r.status_code != 408:
                raise Unsure(f"YouTube stopped the upload: {reason(r)}. Check YouTube Studio before trying again.")
        except httpx.HTTPError:
            pass
        if wait is None:
            break
        sleep(wait)
        try:  # ask how much arrived
            r = client.put(place, headers={"Authorization": f"Bearer {bearer}", "Content-Length": "0", "Content-Range": f"bytes */{size}"})
        except httpx.HTTPError:
            continue
        if r.status_code in (200, 201):
            return r.json()["id"]
        if r.status_code == 308:
            start = int(r.headers["range"].rsplit("-", 1)[1]) + 1 if "range" in r.headers else 0
    raise Unsure("The connection kept dropping. Check YouTube Studio before trying again.")


def post_one(dash: Dashboard, client: httpx.Client, bearer: str, post: dict, sleep=time.sleep) -> str:
    say = lambda **k: dash._call(f"/api/posts/{post['id']}", k)  # noqa: E731
    if say(status="uploading") is None:  # taken by another copy, moved, or the dashboard is out of reach: leave it alone
        return "skipped"
    try:
        yt = upload(client, bearer, video_file(post), details(post), sleep)
    except NotSent as e:
        final = "not on this PC" in str(e) or "made again" in str(e) or "bad episode" in str(e)
        say(status="failed" if final else "scheduled", error=str(e))
        return "failed" if final else "later"
    except Exception as e:  # never send a video twice because of a surprise
        say(status="failed", error=str(e) if isinstance(e, Unsure) else f"{type(e).__name__}. Check YouTube Studio before trying again.")
        return "failed"
    for wait in (2, 10, 30, None):  # it is on YouTube now: losing this answer would leave the calendar wrong
        if say(status="uploaded", youtube_id=yt) is not None or wait is None:
            break
        sleep(wait)
    return "uploaded"


def figures(client: httpx.Client, bearer: str, ids: list[str], start: str, end: str) -> dict[str, dict]:
    """Views, likes and comments now, plus watch time and subscribers from YouTube Analytics (about two days behind)."""
    head = {"Authorization": f"Bearer {bearer}"}
    out: dict[str, dict] = {i: {} for i in ids}
    r = client.get(f"{API}/videos", params={"part": "statistics", "id": ",".join(ids)}, headers=head)
    if r.is_success:
        for v in r.json().get("items", []):
            s = v.get("statistics", {})
            out[v["id"]] |= {k: int(s[y]) for k, y in (("views", "viewCount"), ("likes", "likeCount"), ("comments", "commentCount")) if y in s}
    r = client.get(ANALYTICS, headers=head, params={"ids": "channel==MINE", "startDate": start, "endDate": end, "dimensions": "video",
                   "metrics": "estimatedMinutesWatched,averageViewPercentage,subscribersGained", "filters": "video==" + ",".join(ids),
                   "maxResults": len(ids), "sort": "-estimatedMinutesWatched"})
    if r.is_success:
        for vid, minutes, pct, subs in r.json().get("rows", []) or []:
            if vid in out:
                out[vid] |= {"minutes": minutes, "avg_pct": pct, "subs": subs}
    return out


def results(dash: Dashboard, client: httpx.Client, bearer: str, live: list[dict], now: datetime) -> int:
    def old(p):
        try:
            return (now - datetime.fromisoformat(p["stats_at"].replace("Z", "+00:00"))).total_seconds() > STATS_EVERY
        except ValueError:
            return True
    due = [p for p in live if p.get("youtube_id") and old(p)]
    sent = 0
    for i in range(0, len(due), 50):
        part = due[i:i + 50]
        found = figures(client, bearer, [p["youtube_id"] for p in part], min(p["slot_at"] for p in part)[:10], now.date().isoformat())
        for p in part:
            if found.get(p["youtube_id"]):
                sent += dash._call(f"/api/posts/{p['id']}", {"stats": found[p["youtube_id"]]}) is not None
    return sent


def run(dash: Dashboard, client: httpx.Client | None = None, now: datetime | None = None, sleep=time.sleep) -> str:
    away = from_dashboard(dash) if dash.on else []
    slugs = sorted([*connected(), *away])
    if not slugs or not dash.on:
        return "nothing connected"
    client = client or httpx.Client(timeout=60)
    todo = dash._call(f"/api/posts?shows={','.join(slugs)}") or {}
    said = []
    for slug in slugs:
        due = [p for p in todo.get("due", []) if p.get("show") == slug]
        live = [p for p in todo.get("live", []) if p.get("show") == slug]
        if not due and not live:
            continue
        try:
            bearer = token(client, slug, dash)
        except SignInExpired:
            if slug not in away:  # the dashboard already knows about its own
                dash._call(f"/api/youtube/{slug}", {"problem": "YouTube's sign-in has expired. On the PC, connect the channel again; nothing is posted until then."})
            said.append(f"{slug}: sign-in expired")
            continue
        except Exception as e:
            said.append(f"{slug}: {type(e).__name__}")
            continue
        for p in due:
            what = post_one(dash, client, bearer, p, sleep)
            said.append(f"{p['episode']}#{p['n']}: {what}")
            if what == "later":  # out of allowance or unreachable: the rest would be refused too
                break
        try:
            said.append(f"{slug}: figures for {results(dash, client, bearer, live, now or datetime.now(timezone.utc))}")
        except Exception as e:  # figures are a nicety
            said.append(f"{slug}: figures failed ({type(e).__name__})")
    return "; ".join(said)


def connect(dash: Dashboard, slug: str, client: httpx.Client | None = None, sign_in=auth) -> int:
    if not SLUG.fullmatch(slug) or not (Path("series") / slug).is_dir():
        print(f"There is no project called {slug}.")
        return 1
    ident, secret = _setting("YOUTUBE_CLIENT_ID"), _setting("YOUTUBE_CLIENT_SECRET")
    if not ident or not secret:
        print("Put YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET in the .env file first (see docs/youtube-setup.md).")
        return 1
    try:
        refresh = sign_in(ident, secret, SCOPE)
    except RuntimeError as e:
        print(f"Not connected. {e}")
        return 1
    client = client or httpx.Client(timeout=60)
    r = client.get(f"{API}/channels", params={"part": "snippet", "mine": "true"},
                   headers={"Authorization": f"Bearer {access_token(client, ident, secret, refresh)}"})
    items = r.json().get("items") if r.is_success else None
    if not items:
        print(f"Signed in, but that Google account has no YouTube channel, or YouTube refused ({reason(r)}).")
        return 1
    name = items[0]["snippet"]["title"]
    HOME.mkdir(exist_ok=True)
    (HOME / f"{slug}.json").write_text(json.dumps({"refresh_token": refresh, "channel": name, "channel_id": items[0]["id"]}), encoding="utf-8")
    told = dash._call(f"/api/youtube/{slug}", {"channel": name})
    print(f"Connected: {name}. Approved videos of {slug} now go out in its posting slots." + ("" if told else " (The dashboard could not be told.)"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="autopilot.youtube")
    sub = ap.add_subparsers(dest="what", required=True)
    sub.add_parser("connect").add_argument("--project", required=True)
    sub.add_parser("post")
    a = ap.parse_args(argv)
    if a.what == "connect":
        return connect(Dashboard(), a.project)
    from autopilot import alive
    if not alive.hold(HOME / ".posting"):
        return 0  # the last round is still uploading
    print(datetime.now().isoformat(timespec="seconds"), run(Dashboard()), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
