"""Tells the dashboard (Episodes page) what an episode run is doing, and starts reruns asked for there.

Settings, read from the environment or the project's .env file (never printed):
    DASHBOARD_URL           e.g. https://autopilot-dashboard.<account>.workers.dev
    DASHBOARD_ENGINE_TOKEN  the dashboard's ENGINE_TOKEN secret
Without them every call does nothing, so runs work the same with or without a dashboard.

    python -m autopilot.sitcom.dashboard watch       # on the PC: start new stories and reruns asked for there
    python -m autopilot.sitcom.dashboard story <id>  # one new story: writers' room, then the usual run
    python -m autopilot.sitcom.dashboard show <slug> # one new show: Claude writes it, the painter draws the cast
    python -m autopilot.sitcom.dashboard ideas <slug># next-episode ideas for a show, from its story and comments
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


def _setting(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name]
    env = Path(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    return ""


def stage_of(msg: str) -> tuple[str | None, str | None]:
    """(stage, status) from one runner log line; None where the line says nothing about it."""
    m = msg.lower()
    if m.startswith("run started"):
        return "logic", "running"
    if m.startswith("prepare:"):
        return "logic", ("stopped" if ("stopping" in m or "not voicing" in m) else "running")
    if m.startswith("voices:"):
        if "all lines ready" in m:
            return "render", "running"
        if "waiting" in m:
            return "voices", "waiting"
        if "stopping" in m or "gave up" in m:
            return "voices", "stopped"
        return "voices", "running"
    if m.startswith("shorts:"):
        return "render", "running"
    if m.startswith("render:"):
        return ("render", "failed") if "failed" in m else ("done", "awaiting_approval")
    return None, None


class Dashboard:
    def __init__(self, url: str | None = None, token: str | None = None, opener=urllib.request.urlopen):
        self.url = (url if url is not None else _setting("DASHBOARD_URL")).rstrip("/")
        self.token = token if token is not None else _setting("DASHBOARD_ENGINE_TOKEN")
        self.person = os.environ.get("DASHBOARD_PERSON", "")  # whose work this run does; empty is the owner's
        self._open = opener

    @property
    def on(self) -> bool:
        return bool(self.url and self.token)

    def _call(self, path: str, body: dict | None = None, timeout: float = 15) -> dict | None:
        if not self.on:
            return None
        req = urllib.request.Request(f"{self.url}{path}", method="POST" if body is not None else "GET",
                                     data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": f"Bearer {self.token}", "content-type": "application/json",
                                              "User-Agent": "youtube-autopilot",
                                              **({"X-Person": self.person} if self.person else {})})
        try:
            with self._open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except Exception:  # the dashboard must never stop a run
            return None

    def report(self, run_id: str, **fields) -> dict | None:
        return self._call(f"/api/episodes/{run_id}", {k: v for k, v in fields.items() if v is not None})

    def episodes(self) -> list[dict]:
        return (self._call("/api/episodes") or {}).get("episodes", [])


DEFAULT_SHOW = "bangla-comedy"


def show_dir(slug: str | None) -> Path:
    """series/<slug>, only for a plain folder name that exists; otherwise the Bangla comedy."""
    if slug and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", slug) and (Path("series") / slug / "bible.md").exists():
        return Path("series") / slug
    return Path("series") / DEFAULT_SHOW


def playable(script: Path, show: Path) -> bool:
    """False when a script names a person or place the show has no drawing, voice or picture for."""
    from autopilot.shows.show import load
    from autopilot.writers_room import can_show, not_shown
    return not not_shown(json.loads(script.read_text(encoding="utf-8")), can_show(show, load(show).art))


def story(dash: "Dashboard", run_id: str, run=subprocess.run, runner=None, resume: bool = False) -> int:
    """A story started from the dashboard's New page: the writers' room writes it from the idea, then the run goes on.
    resume (the dashboard's Continue): keep a script already written, and take Continue on a script that waited for
    sign-off as the owner's go-ahead."""
    from autopilot import alive
    if not alive.hold(alive.marker(Path("out", run_id))):
        return 1
    info = dash._call(f"/api/episodes/{run_id}") or {}
    brief = info.get("brief", "")
    show = show_dir(info.get("series"))
    if not brief:
        dash.report(run_id, status="failed", detail="No idea was saved with this story.")
        return 1
    out = Path("out", run_id)
    room = out / "room"
    room.mkdir(parents=True, exist_ok=True)
    script = room / "script.json"
    if resume and script.exists() and not playable(script, show):
        dash.report(run_id, log_append="continue: the script used someone or somewhere the show cannot draw; writing it again")
        resume = False  # a new script, so Continue is not a sign-off of it
    if resume and script.exists():
        dash.report(run_id, status="running", detail="Continuing with the script already written.",
                    log_append="continue: keeping the written script")
        code = 0
    else:
        dash.report(run_id, stage="script", status="running", detail="The writers' room is writing and judging the script.",
                    log_append="writers' room: started")
        script.unlink(missing_ok=True)
        with (out / "room.log").open("a", encoding="utf-8") as log:
            code = run([sys.executable, "-m", "autopilot.writers_room", "write", "--bible", str(show / "bible.md"), "--brief", brief,
                        "--out", str(room), "--name", "script"], stdout=log, stderr=subprocess.STDOUT).returncode
    if code != 0 or not script.exists():
        tail = (out / "room.log").read_text(encoding="utf-8")[-600:]
        stop = "not signed in" if "Not logged in" in tail else "failed"
        dash.report(run_id, status="failed", detail=f"The writers' room {stop}; see the log.", log_append=tail)
        return 1
    ep = json.loads(script.read_text(encoding="utf-8"))
    panel = (room / "script.md").read_text(encoding="utf-8") if (room / "script.md").exists() else ""
    if ep.get("flags") and resume:
        dash.report(run_id, log_append="continue: the owner signed off the script (" + ", ".join(ep["flags"]) + ")")
    elif ep.get("flags"):
        dash.report(run_id, stage="script", status="stopped", title=ep.get("title"),
                    detail="The script touches religion or a group of people: it waits for your sign-off before voicing.",
                    logic_report=panel, log_append="writers' room: needs the owner's sign-off: " + ", ".join(ep["flags"]))
        return 1
    episode = out / "episode.json"
    episode.write_text(json.dumps(ep, ensure_ascii=False, indent=1), encoding="utf-8")
    dash.report(run_id, stage="logic", status="running", title=ep.get("title"), episode_file=episode.as_posix(),
                log_append="writers' room: script ready")
    if runner is None:
        from autopilot.sitcom.run import Runner
        runner = Runner(episode, out, [], dashboard=dash, show=str(show))
    return runner.main()


def thumbnail(img, height: int = 360) -> str:
    """A small picture as a data: URL for the dashboard (PNG keeps the cut-out's transparency)."""
    import base64
    import io
    from PIL import Image
    im = img if not isinstance(img, (str, Path)) else Image.open(img)
    im = im.convert("RGBA")
    im = im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS)
    if im.width > height * 2:
        im = im.resize((height * 2, round(im.height * height * 2 / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    if im.getextrema()[3][0] < 255:
        im.save(buf, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    im.convert("RGB").save(buf, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def send_pictures(dash: "Dashboard", show_dir: Path) -> None:
    """Characters (their neutral face) and places, as small previews on the show's page."""
    import json as _json
    from autopilot.shows.show import load
    show = load(show_dir)
    cast = _json.loads((show_dir / "cast.json").read_text(encoding="utf-8"))
    for key, c in cast["characters"].items():
        if c.get("art") and (show_dir / c["art"] / "neutral.png").exists():
            dash._call(f"/api/shows/{show.slug}/media", {"kind": "character", "name": key, "data": thumbnail(show_dir / c["art"] / "neutral.png")})
        elif c.get("rig"):
            from autopilot.sitcom import rig
            dash._call(f"/api/shows/{show.slug}/media", {"kind": "character", "name": key, "data": thumbnail(rig.CAST[c["rig"]]("neutral"))})
    for place in sorted((show_dir / "places").glob("*.jpg")):
        dash._call(f"/api/shows/{show.slug}/media", {"kind": "place", "name": place.stem.lower()[:40], "data": thumbnail(place, 240)})


def sync_shows(dash: "Dashboard") -> None:
    """Every show folder on this PC appears on the dashboard (the Bangla comedy included), with its pictures."""
    from autopilot.shows.show import all_shows
    known = {s["slug"] for s in (dash._call("/api/shows") or {}).get("shows", [])}
    for show in all_shows():
        if show.slug in known:
            continue
        dash._call(f"/api/shows/{show.slug}", {"name": show.name, "genre": show.genre, "language": show.language,
                                                "premise": show.premise, "look": show.look, "status": "ready", "detail": ""})
        send_pictures(dash, show.dir)


def build_show(dash: "Dashboard", slug: str, llm=None, painter=None, sleep=time.sleep) -> int:
    """A show started from the dashboard: Claude writes the bible and cast, the painter draws everyone."""
    from autopilot.shows import create, paint
    from autopilot.shows.show import load
    info = next((s for s in (dash._call("/api/shows") or {}).get("shows", []) if s.get("slug") == slug), None)
    if not info:
        return 1
    d = Path("series") / slug
    if not (d / "bible.md").exists():
        dash._call(f"/api/shows/{slug}", {"status": "building", "detail": "Claude is writing the show's rules, cast and places."})
        try:
            if llm is None:
                from autopilot.claude_cli import ClaudeCLI
                llm = ClaudeCLI("opus")
            create.create(llm, slug, info["name"], info["genre"], info.get("language", "bangla"), info["premise"],
                          info.get("characters", ""), info.get("look", ""))
        except Exception as e:  # report and stop; nothing half-written is kept
            import shutil
            shutil.rmtree(d, ignore_errors=True)
            dash._call(f"/api/shows/{slug}", {"status": "failed", "detail": f"Writing the show failed: {str(e)[:300]}"})
            return 1
    show = load(d)
    from autopilot.sitcom.run import places_in_bible
    places = places_in_bible(show.bible.read_text(encoding="utf-8"))
    painter = painter or paint.Painter()
    for attempt in range(1, 48):
        dash._call(f"/api/shows/{slug}", {"status": "painting", "look": show.look,
                                           "detail": "Painting every character and place (each face is drawn from one master picture)."})
        try:
            create.paint_cast(show, painter, log=lambda m: None)
            for name, desc in list(places.items())[:5]:
                paint.paint_place(painter, d, name, desc, show.look, log=lambda m: None)
            break
        except paint.PaintError as e:
            send_pictures(dash, d)
            dash._call(f"/api/shows/{slug}", {"status": "painting", "detail": f"{e}; trying again in an hour."})
            sleep(3600)
    else:
        dash._call(f"/api/shows/{slug}", {"status": "failed", "detail": "Painting kept failing."})
        return 1
    send_pictures(dash, d)
    dash._call(f"/api/shows/{slug}", {"status": "ready", "detail": f"{len(json.loads(show.cast.read_text(encoding='utf-8'))['characters'])} characters painted."})
    return 0


def make_ideas(dash: "Dashboard", slug: str, llm=None) -> int:
    """Claude pitches the show's next episodes from its bible, the episodes so far and the team's comments."""
    from autopilot.shows import ideas
    from autopilot.shows.show import load
    d = Path("series") / slug
    if not (d / "bible.md").exists():
        return 1
    context = dash._call(f"/api/shows/{slug}/context") or {}
    if llm is None:
        from autopilot.claude_cli import ClaudeCLI
        llm = ClaudeCLI("opus")
    dash._call(f"/api/shows/{slug}/ideas", {"ideas": ideas.suggest(llm, load(d), context)})
    return 0


STALE = 3 * 60  # a run silent this long, whose lock nobody holds, is marked stopped


def age(stamp: str | None) -> float:
    from datetime import datetime, timezone
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))).total_seconds()
    except ValueError:
        return 1e9


def check_runs(dash: "Dashboard", episodes: list[dict], start) -> None:
    """Marks runs that died (PC off, crash) as stopped, and carries out Continue and Start over from the dashboard."""
    from autopilot import alive
    for e in episodes:
        run_id = e.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", run_id):
            continue
        out = Path("out", run_id)
        live = alive.is_held(alive.marker(out))
        if e.get("status") in ("running", "waiting") and not live and age(e.get("updated_at")) > STALE:
            dash.report(run_id, status="stopped", detail="The run on the PC stopped (the PC was off, or it crashed). Tap Continue.",
                        log_append="watcher: no live process for this run; marked stopped")
            continue
        if e.get("resume"):
            if live:
                dash.report(run_id, resume_taken=True, log_append="continue: already running")
                continue
            dash.report(run_id, resume_taken=True, status="running", detail="Continuing on the PC from where it stopped.",
                        log_append="continue: asked on the dashboard")
            ep_file = e.get("episode_file") or ""
            if ep_file and Path(ep_file).exists():
                start([sys.executable, "-m", "autopilot.sitcom.run", "--episode", ep_file, "--out", str(out),
                       "--show", str(show_dir(e.get("series")))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "story", run_id, "--resume"],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def apply_settings(dash: "Dashboard", s: dict) -> bool:
    """A project's name, look or language changed on the dashboard: write it into the show folder's show.json."""
    from autopilot.shows.show import load
    slug = s.get("slug", "")
    d = Path("series") / slug
    if (s.get("kind") or "series") != "series" or not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", slug) or not (d / "bible.md").exists():
        return False
    show = load(d)
    show.name = s.get("name") or show.name
    show.look = s.get("look") or show.look
    if s.get("language") in ("bangla", "english"):
        show.language = s["language"]
    show.save()
    dash._call(f"/api/shows/{slug}", {"settings_taken": True})
    return True


POST_EVERY = 5 * 60  # seconds between looks for videos to upload
IDEAS_WAIT = 30 * 60  # one ideas run per show per half hour, however often the button is pressed


def watch(dash: Dashboard, every: int = 60, sleep=time.sleep, start=subprocess.Popen, once: bool = False):
    """Starts each new show, new story and rerun asked for on the dashboard, in the background."""
    from autopilot import usage
    try:
        sync_shows(dash)
    except Exception:  # a picture that fails to send must not stop the watcher
        pass
    asked: dict[str, float] = {}
    posted = 0.0
    while True:
        for s in (dash._call("/api/shows") or {}).get("shows", []):
            slug = s.get("slug", "")
            if s.get("settings_dirty"):
                apply_settings(dash, s)
            if s.get("ideas_wanted") and s.get("status") == "ready" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", slug) \
                    and time.time() - asked.get(slug, 0) > IDEAS_WAIT:
                asked[slug] = time.time()
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "ideas", slug],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if s.get("status") == "queued" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", s.get("slug", "")):
                dash._call(f"/api/shows/{s['slug']}", {"status": "building", "detail": "Picked up by the PC."})
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "show", s["slug"]],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        dash._call("/api/engine", {"detail": "watching", "usage": usage.today()})
        if time.time() - posted > POST_EVERY and any(Path(".youtube").glob("*.json")):  # a channel is connected on this PC
            posted = time.time()
            Path("out").mkdir(exist_ok=True)
            with Path("out", "youtube.log").open("a", encoding="utf-8") as log:
                start([sys.executable, "-m", "autopilot.youtube", "post"], stdout=log, stderr=subprocess.STDOUT)
        episodes = dash.episodes()
        check_runs(dash, episodes, start)
        for e in episodes:
            if e.get("rerun") and not e.get("episode_file") and e.get("brief"):  # Start over before a script existed
                dash.report(e["id"], rerun_taken=True, status="running", stage="script", detail="Starting over on the PC.",
                            log_append="start over: asked on the dashboard")
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "story", e["id"]],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                continue
            if e.get("status") == "queued" and e.get("brief"):
                dash.report(e["id"], status="running", detail="Picked up by the PC.")
                start([sys.executable, "-m", "autopilot.sitcom.dashboard", "story", e["id"]],
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                continue
            if not e.get("rerun") or not e.get("episode_file"):
                continue
            base = re.sub(r"-r\d+$", "", e["id"])
            n = 2
            while Path("out", f"{base}-r{n}").exists():
                n += 1
            out = Path("out", f"{base}-r{n}")
            dash.report(e["id"], rerun_taken=True, log_append=f"rerun started as {out.name}")
            out.mkdir(parents=True)
            start([sys.executable, "-m", "autopilot.sitcom.run", "--episode", e["episode_file"], "--out", str(out),
                   "--show", str(show_dir(e.get("series")))],
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if once:
            return
        sleep(every)


if __name__ == "__main__":
    d = Dashboard()
    if not d.on:
        sys.exit("DASHBOARD_URL and DASHBOARD_ENGINE_TOKEN are not set")
    if sys.argv[1:] == ["watch"]:
        import socket
        guard = socket.socket()
        try:  # one watcher per PC: a second copy (autostart plus a manual start) would start every run twice
            guard.bind(("127.0.0.1", 47613))
        except OSError:
            sys.exit("a watcher is already running on this PC")
        watch(d)
    elif len(sys.argv) == 3 and sys.argv[1] == "ideas" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", sys.argv[2]):
        sys.exit(make_ideas(d, sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == "show" and re.fullmatch(r"[a-z0-9][a-z0-9-]{1,60}", sys.argv[2]):
        sys.exit(build_show(d, sys.argv[2]))
    elif len(sys.argv) == 4 and sys.argv[1] == "story" and sys.argv[3] == "--resume" and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", sys.argv[2]):
        sys.exit(story(d, sys.argv[2], resume=True))
    elif len(sys.argv) == 3 and sys.argv[1] == "story" and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", sys.argv[2]):
        sys.exit(story(d, sys.argv[2]))
    else:
        sys.exit(__doc__)
