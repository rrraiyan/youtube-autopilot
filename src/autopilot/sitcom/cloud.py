"""The shows engine on GitHub's computers: does what the PC watcher does, once, then stops.

    python -m autopilot.sitcom.cloud check    # is anything waiting? prints work=true or work=false (standard library only)
    python -m autopilot.sitcom.cloud run      # do it: shows, stories, Continue, Start over, ideas, posting

A cloud machine starts empty and lasts at most six hours, so everything a run needs lives in the project's private storage
(the same S3_* settings as the explainers) and is saved there every few minutes:
    shows/series/<show>/     bible, cast, painted characters and places
    shows/out/<run>/         one episode's script, voices, logs and videos
    shows/usage/             today's count of free requests
    episodes/<run>/episode-*.mp4 the finished episode, for the dashboard to play
A run that meets a long wait (a free daily allowance is used up) or the time limit is parked as "waiting"; the next start
takes it up again from the last finished step.

The repository is public and so are its job logs: nothing about a show, a script or an error text is printed here. Those go
to the dashboard and to the private run folder.

Run either this or the PC watcher against one dashboard, not both.

Each person has a run of their own, on their own keys (DASHBOARD_PERSON; empty is the owner's). Both can be at work at
once. Posting belongs to the owner's run alone, so nothing is uploaded twice.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from autopilot.sitcom import dashboard as pc

S3_KEYS = ("S3_ENDPOINT", "S3_BUCKET", "S3_REGION", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")
RUN_ID = re.compile(r"(?!\.+$)[A-Za-z0-9._-]{1,80}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{1,60}")
HOURS = 5.0  # GitHub ends a job at six hours; the rest is for saving
LAST_START = 20 * 60  # no new piece of work with less than this left
LONG_WAIT = 15 * 60  # a wait this long is not worth holding a machine for
SAVE_EVERY = 5 * 60
SILENT = 60 * 60  # a run marked running that has said nothing for this long was cut off
WAITING = "Waiting for a free daily allowance (voices reset at 14:00 Dhaka time). It continues by itself."
OUT_OF_TIME = "This cloud session's time ran out. The next one continues by itself."


class Paused(Exception):
    """Stop here and let a later job go on; the message is shown on the dashboard."""


class StorageError(Exception):
    pass


class Clock:
    def __init__(self, hours: float = HOURS, now=time.monotonic, sleep=time.sleep):
        self._now, self._sleep = now, sleep
        self.end = now() + hours * 3600

    def left(self) -> float:
        return self.end - self._now()

    def sleep(self, seconds: float) -> None:
        """For the runner's own waits: short ones are waited out, long ones park the run."""
        if seconds >= LONG_WAIT:
            raise Paused(WAITING)
        if seconds >= self.left():
            raise Paused(OUT_OF_TIME)
        self._sleep(seconds)


class Storage:
    """Folders in the private bucket, through the `aws` command that GitHub's machines already have."""

    def __init__(self, env=None, run=subprocess.run):
        self.env, self._run = os.environ if env is None else env, run
        self._known: dict[Path, tuple] = {}  # files as they were when last fetched or saved

    @property
    def on(self) -> bool:
        return all(self.env.get(k) for k in S3_KEYS)

    def _aws(self, *args: str) -> None:
        keys = {"AWS_ACCESS_KEY_ID": self.env["S3_ACCESS_KEY_ID"], "AWS_SECRET_ACCESS_KEY": self.env["S3_SECRET_ACCESS_KEY"],
                "AWS_DEFAULT_REGION": self.env["S3_REGION"], "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
                "AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required"}
        r = self._run(["aws", "s3", *args, "--endpoint-url", self.env["S3_ENDPOINT"], "--only-show-errors"],
                      env={**os.environ, **keys}, capture_output=True, text=True)
        if r.returncode != 0:  # aws's own words can hold the bucket's name and a file's name: keep them out of the log
            raise StorageError(f"storage {args[0]} failed (exit {r.returncode})")

    def _url(self, key: str) -> str:
        return f"s3://{self.env['S3_BUCKET']}/{key}"

    def fetch(self, key: str, dest: Path) -> None:
        # cp, not sync: a fresh checkout's files look newer than the stored ones, and sync would keep the older text
        dest.mkdir(parents=True, exist_ok=True)
        self._aws("cp", self._url(f"{key}/"), str(dest), "--recursive")
        self._known.update(self._files(dest))

    @staticmethod
    def _files(folder: Path) -> dict[Path, tuple]:
        return {f: (f.stat().st_mtime_ns, f.stat().st_size) for f in folder.rglob("*") if f.is_file()}

    def save(self, folder: Path, key: str, changed_only: bool = False) -> None:
        """changed_only: for folders two runs share, so that one never puts its older copies over the other's work."""
        if not folder.is_dir():
            return
        which, now = ["--exclude", "*.running", "--exclude", "*.part.*"], {}
        if changed_only:
            now = {f: v for f, v in self._files(folder).items() if self._known.get(f) != v}
            if not now:
                return
            which = ["--exclude", "*", *(x for f in now for x in ("--include", f.relative_to(folder).as_posix())), *which]
        self._aws("sync", str(folder), self._url(f"{key}/"), *which)
        self._known.update(now)

    def put(self, file: Path, key: str) -> None:
        self._aws("cp", str(file), self._url(key), "--content-type", "video/mp4")


def waiting_work(dash) -> tuple[list[dict], list[dict]]:
    """(shows, episodes) that want something done. None from the dashboard (unreachable, refused) is an error, not 'nothing'."""
    shows, episodes = dash._call("/api/shows"), dash._call("/api/episodes")
    if shows is None or episodes is None:
        raise ConnectionError("the dashboard did not answer")
    return ([s for s in shows.get("shows", []) if (s.get("kind") or "series") == "series" and SLUG.fullmatch(s.get("slug", ""))
             and (s.get("status") in ("queued", "building", "painting") or s.get("settings_dirty") or (s.get("ideas_wanted") and s.get("status") == "ready"))],
            [e for e in episodes.get("episodes", []) if RUN_ID.fullmatch(e.get("id", ""))
             and (e.get("status") in ("queued", "waiting") or e.get("resume") or e.get("rerun") or cut_off(e))])


def cut_off(e: dict) -> bool:
    return e.get("status") == "running" and pc.age(e.get("updated_at")) > SILENT


def next_run(run_id: str, taken: set[str]) -> str:
    """The name for a Start over: ep01-v4, ep01-v4-r2, ep01-v4-r3..."""
    base, n = re.sub(r"-r\d+$", "", run_id), 2
    while f"{base}-r{n}" in taken:
        n += 1
    return f"{base}-r{n}"


def make_runner(episode: Path, out: Path, dash, show: Path, clock: Clock):
    from autopilot.sitcom.run import Runner

    class CloudRunner(Runner):
        def run(self, args):
            with self.log_path.open("a", encoding="utf-8") as f:
                try:
                    r = subprocess.run([sys.executable, "-m", *args], stdout=f, stderr=subprocess.STDOUT, timeout=max(1, clock.left()))
                except subprocess.TimeoutExpired:
                    raise Paused(OUT_OF_TIME) from None
            return r.returncode, self.log_path.read_text(encoding="utf-8")[-1500:]

    return CloudRunner(episode, out, [], sleep=clock.sleep, dashboard=dash, show=show.as_posix())


class Engine:
    def __init__(self, dash, storage: Storage, clock: Clock, runner=make_runner, run=subprocess.run, claude: bool = True, person: str = ""):
        self.person, self.usage = person, f"shows/usage-{person}" if person else "shows/usage"
        self.dash, self.storage, self.clock, self._runner, self._run, self.claude = dash, storage, clock, runner, run, claude
        self.current: str | None = None  # the run being worked on, saved by the background thread
        self.seen: set[tuple] = set()  # each piece of work is tried once per job, so one that cannot start never loops
        self.parked: set[str] = set()  # left for a later job
        self.failed = 0
        self._saving = threading.Lock()

    # ---- keeping things ----

    def save(self) -> None:
        with self._saving:
            self.storage.save(Path("series"), "shows/series", changed_only=True)
            self.storage.save(Path("cache/usage"), self.usage)
            if self.current:
                self.storage.save(Path("out", self.current), f"shows/out/{self.current}")

    def background(self, stop: threading.Event) -> None:
        """Tells the dashboard every minute that the cloud is at work, and saves every few minutes."""
        from autopilot import usage
        last = time.monotonic()
        while True:
            self.dash._call("/api/engine", {"detail": "cloud", "usage": usage.today()})
            if time.monotonic() - last > SAVE_EVERY:
                last = time.monotonic()
                try:
                    self.save()
                except StorageError as e:  # the save at the end of the piece of work decides
                    print(f"cloud: {e}; trying again later", flush=True)
            if stop.wait(60):
                return

    # ---- episodes ----

    def episode(self, e: dict, taken: set[str]) -> None:
        run_id = e["id"]
        if e.get("rerun") and e.get("episode_file"):
            source = Path(e["episode_file"])
            run_id = next_run(e["id"], taken)
            if source.parts[:1] == ("out",) and len(source.parts) == 3 and RUN_ID.fullmatch(source.parts[1]):
                self.storage.fetch(f"shows/out/{source.parts[1]}", Path("out", source.parts[1]))
            if not self._inside(source):
                self.dash.report(e["id"], rerun_taken=True, status="failed", detail="Its script is not in the cloud storage, so it cannot start over.")
                self.failed += 1
                return
            out = Path("out", run_id)
            out.mkdir(parents=True, exist_ok=True)
            # its own copy, so the new run does not need the old one's folder to continue later
            episode = out / "episode.json"
            shutil.copyfile(source, episode)
            self.dash.report(e["id"], rerun_taken=True, log_append=f"start over: running in the cloud as {run_id}")
            self._work(run_id, lambda: self._runner(episode, out, self.dash, pc.show_dir(e.get("series")), self.clock).main())
            return

        self.storage.fetch(f"shows/out/{run_id}", Path("out", run_id))
        out = Path("out", run_id)
        if cut_off(e) and not e.get("resume") and not e.get("rerun"):
            self.dash.report(run_id, status="stopped", detail="The run was cut off. Tap Continue.", log_append="cloud: found cut off; marked stopped")
            return
        fresh, asked = bool(e.get("rerun")) or e.get("status") == "queued", bool(e.get("resume"))
        self.dash.report(run_id, status="running", detail="Picked up by the cloud.", rerun_taken=True if e.get("rerun") else None,
                         resume_taken=True if asked else None, log_append="cloud: started" if fresh else "cloud: continuing")
        named, own = Path(e.get("episode_file") or "-"), out / "episode.json"
        script = named if self._inside(named) else own if own.exists() else None
        runner = lambda path: self._runner(path, out, self.dash, pc.show_dir(e.get("series")), self.clock)  # noqa: E731
        # a script written here that the show cannot put on screen goes back to the writers instead of failing again
        redo = asked and script and (out / "room" / "script.json").exists() and not pc.playable(script, pc.show_dir(e.get("series")))
        if script and not fresh and not redo:
            self._work(run_id, lambda: runner(script).main())
        else:
            # only a tap on Continue counts as the owner's sign-off of a script that was held back
            self._work(run_id, lambda: pc.story(self.dash, run_id, run=self._timed, runner=runner(own), resume=asked))

    @staticmethod
    def _inside(path: Path) -> bool:
        """A script the dashboard names must be one of ours: under series/ or out/, and there."""
        return path.parts[:1] in (("series",), ("out",)) and ".." not in path.parts and path.is_file()

    def _timed(self, *args, **kw):
        try:
            return self._run(*args, timeout=max(1, self.clock.left()), **kw)
        except subprocess.TimeoutExpired:
            raise Paused(OUT_OF_TIME) from None

    def _work(self, run_id: str, job) -> None:
        self.current = run_id
        try:
            code = job()
            if code == 0:
                self._deliver(run_id)
            else:
                self.failed += 1
        except Paused as e:
            self.parked.add(run_id)
            self.dash.report(run_id, status="waiting", detail=str(e), log_append=f"cloud: {e}")
            print("cloud: an episode is parked; a later job continues it", flush=True)
        except StorageError:
            raise
        except Exception as e:
            self.failed += 1
            self.dash.report(run_id, status="failed", detail=f"The cloud run broke ({type(e).__name__}). Tap Continue to try again.",
                             log_append=f"cloud: {type(e).__name__}: {str(e)[:300]}")
        finally:
            try:
                self.save()
            finally:
                self.current = None

    def _deliver(self, run_id: str) -> None:
        """The finished episode to where the dashboard plays videos from, with its index at the front so phones can start it."""
        from autopilot.checks import ffmpeg_exe
        out = Path("out", run_id)
        ready = out / "episode.part.mp4"
        r = self._run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(out / "episode.mp4"), "-c", "copy", "-movflags", "+faststart", str(ready)],
                      capture_output=True)
        if r.returncode != 0:
            raise RuntimeError("the finished video could not be read")
        with ready.open("rb") as f:  # a new cut gets a new name: the dashboard then asks for approval again
            key = f"episodes/{run_id}/episode-{hashlib.file_digest(f, 'sha256').hexdigest()[:8]}.mp4"
        self.storage.put(ready, key)
        ready.unlink(missing_ok=True)
        if self.dash.report(run_id, stage="done", status="awaiting_approval", video_key=key, log_append="cloud: the video is in the storage") is None:
            raise RuntimeError("the dashboard did not take the finished video")

    # ---- shows ----

    def show(self, s: dict) -> None:
        slug = s["slug"]
        try:
            if s.get("settings_dirty"):
                pc.apply_settings(self.dash, s)
            if s.get("status") in ("queued", "building", "painting"):
                self.failed += pc.build_show(self.dash, slug, sleep=self.clock.sleep) != 0
            elif s.get("ideas_wanted"):
                self.failed += pc.make_ideas(self.dash, slug) != 0
        except Paused:
            self.parked.add(slug)
            self.dash._call(f"/api/shows/{slug}", {"detail": "Waiting for the free painting allowance. It continues by itself."})
        except Exception as e:
            self.failed += 1
            print(f"cloud: a show's step failed ({type(e).__name__})", flush=True)
        self.save()

    # ---- posting ----

    def post(self) -> None:
        """Uploads what is due, for shows whose channel is connected on the dashboard or in YOUTUBE_CHANNELS, which holds
        {"<show>": {"refresh_token": "..."}}. With neither, nothing is posted."""
        raw = os.environ.get("YOUTUBE_CHANNELS")
        if not raw and not posts(self.dash):
            return
        from autopilot import youtube
        try:
            channels = {k: v for k, v in json.loads(raw or "{}").items() if youtube.SLUG.fullmatch(k) and v.get("refresh_token")}
        except (ValueError, AttributeError):
            print("cloud: YOUTUBE_CHANNELS is not in the right form; nothing posted", flush=True)
            self.failed += 1
            return
        youtube.HOME.mkdir(exist_ok=True)
        for slug, v in channels.items():
            (youtube.HOME / f"{slug}.json").write_text(json.dumps({"refresh_token": v["refresh_token"]}), encoding="utf-8")
        todo = self.dash._call(f"/api/posts?shows={','.join([*channels, *youtube.from_dashboard(self.dash)])}") or {}
        for run_id in {str(p.get("episode")) for p in todo.get("due", [])}:
            if RUN_ID.fullmatch(run_id):
                self.storage.fetch(f"shows/out/{run_id}", Path("out", run_id))
        youtube.run(self.dash)

    # ---- the job ----

    def main(self) -> int:
        self.storage.fetch("shows/series", Path("series"))
        self.storage.fetch(self.usage, Path("cache/usage"))
        stop = threading.Event()
        beat = threading.Thread(target=self.background, args=(stop,), daemon=True)
        beat.start()
        try:
            if not self.person:
                self.post()
            if self.claude:
                try:
                    if not self.person:
                        pc.sync_shows(self.dash)
                except Exception as e:  # a preview picture that fails to send must not stop the work
                    print(f"cloud: a show's pictures could not be sent ({type(e).__name__})", flush=True)
                while self.clock.left() > LAST_START and self.step():
                    pass
            else:
                print("cloud: the Claude or Gemini key is not set, so shows and episodes wait", flush=True)
                self.failed += 1
        finally:
            stop.set()
            beat.join(timeout=30)
        print("cloud: finished" + (f"; {self.failed} piece(s) of work need a look on the dashboard" if self.failed else ""), flush=True)
        return 1 if self.failed else 0

    def step(self) -> bool:
        """One piece of work; False when nothing is left that this job has not tried."""
        shows, episodes = waiting_work(self.dash)
        for kind, items, do in (("show", shows, self.show), ("episode", episodes, None)):
            for x in items:
                name = x.get("slug") or x.get("id")
                key = (kind, name, x.get("status"), bool(x.get("rerun")), bool(x.get("resume")))
                if key in self.seen or name in self.parked:
                    continue
                self.seen.add(key)
                print(f"cloud: working on {'a show' if kind == 'show' else 'an episode'}", flush=True)
                if do:
                    do(x)
                else:
                    every = self.dash.episodes()
                    self.episode(x, {i.get("id", "") for i in every})
                return True
        return False


def posts(dash) -> bool:
    """Is any show's channel connected on the dashboard? Standard library only, like `check`."""
    return bool((dash._call("/api/youtube") or {}).get("shows"))


def check(dash, person: str = "") -> bool:
    shows, episodes = waiting_work(dash)
    return bool(shows or episodes) or not person and bool(os.environ.get("YOUTUBE_CHANNELS") or posts(dash))


def knows(dash, person: str) -> bool:
    """False for a dashboard too old to tell people apart: it would hand this run the owner's work."""
    answer = dash._call("/api/episodes")
    return answer is None or answer.get("runner", "").lower() == f"invite:{person}".lower()  # no answer: check() says so


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    dash = pc.Dashboard()
    if argv not in (["check"], ["run"]):
        print(__doc__)
        return 2
    if not dash.on:
        print("DASHBOARD_URL and DASHBOARD_ENGINE_TOKEN are not set")
        return 2
    person = os.environ.get("DASHBOARD_PERSON", "")
    try:
        if argv == ["check"]:
            if person and os.environ.get("KEYS_READY") == "false":  # not set up yet is not a failure
                print("cloud: this person's Claude or Gemini key is not added yet\nwork=false")
                return 0
            if person and not knows(dash, person):
                print("cloud: the dashboard needs its update before this person's work can run\nwork=false")
                return 0
            print(f"work={'true' if check(dash, person) else 'false'}")
            return 0
        storage = Storage()
        if not storage.on:
            print("The S3_* storage settings are not all set")
            return 2
        return Engine(dash, storage, Clock(), person=person,
                      claude=bool(os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") and os.environ.get("GEMINI_API_KEY"))).main()
    except (ConnectionError, StorageError) as e:  # both are our own words
        print(f"cloud: {e}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
