"""Tells the dashboard (Episodes page) what an episode run is doing, and starts reruns asked for there.

Settings, read from the environment or the project's .env file (never printed):
    DASHBOARD_URL           e.g. https://autopilot-dashboard.<account>.workers.dev
    DASHBOARD_ENGINE_TOKEN  the dashboard's ENGINE_TOKEN secret
Without them every call does nothing, so runs work the same with or without a dashboard.

    python -m autopilot.sitcom.dashboard watch       # on the PC: start new stories and reruns asked for there
    python -m autopilot.sitcom.dashboard story <id>  # one new story: writers' room, then the usual run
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
    if m.startswith("render:"):
        return ("render", "failed") if "failed" in m else ("done", "awaiting_approval")
    return None, None


class Dashboard:
    def __init__(self, url: str | None = None, token: str | None = None, opener=urllib.request.urlopen):
        self.url = (url if url is not None else _setting("DASHBOARD_URL")).rstrip("/")
        self.token = token if token is not None else _setting("DASHBOARD_ENGINE_TOKEN")
        self._open = opener

    @property
    def on(self) -> bool:
        return bool(self.url and self.token)

    def _call(self, path: str, body: dict | None = None) -> dict | None:
        if not self.on:
            return None
        req = urllib.request.Request(f"{self.url}{path}", method="POST" if body is not None else "GET",
                                     data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": f"Bearer {self.token}", "content-type": "application/json",
                                              "User-Agent": "youtube-autopilot"})
        try:
            with self._open(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except Exception:  # the dashboard must never stop a run
            return None

    def report(self, run_id: str, **fields) -> dict | None:
        return self._call(f"/api/episodes/{run_id}", {k: v for k, v in fields.items() if v is not None})

    def episodes(self) -> list[dict]:
        return (self._call("/api/episodes") or {}).get("episodes", [])


BIBLE = "series/bangla-comedy/bible.md"


def story(dash: "Dashboard", run_id: str, run=subprocess.run, runner=None) -> int:
    """A story started from the dashboard's New page: the writers' room writes it from the idea, then the run goes on."""
    info = dash._call(f"/api/episodes/{run_id}") or {}
    brief = info.get("brief", "")
    if not brief:
        dash.report(run_id, status="failed", detail="No idea was saved with this story.")
        return 1
    out = Path("out", run_id)
    room = out / "room"
    room.mkdir(parents=True, exist_ok=True)
    dash.report(run_id, stage="script", status="running", detail="The writers' room is writing and judging the script.",
                log_append="writers' room: started")
    with (out / "room.log").open("a", encoding="utf-8") as log:
        r = run([sys.executable, "-m", "autopilot.writers_room", "write", "--bible", BIBLE, "--brief", brief,
                 "--out", str(room), "--name", "script"], stdout=log, stderr=subprocess.STDOUT)
    script = room / "script.json"
    if r.returncode != 0 or not script.exists():
        tail = (out / "room.log").read_text(encoding="utf-8")[-600:]
        stop = "not signed in" if "Not logged in" in tail else "failed"
        dash.report(run_id, status="failed", detail=f"The writers' room {stop}; see the log.", log_append=tail)
        return 1
    ep = json.loads(script.read_text(encoding="utf-8"))
    panel = (room / "script.md").read_text(encoding="utf-8") if (room / "script.md").exists() else ""
    if ep.get("flags"):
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
        runner = Runner(episode, out, [], dashboard=dash)
    return runner.main()


def watch(dash: Dashboard, every: int = 60, sleep=time.sleep, start=subprocess.Popen, once: bool = False):
    """Starts each new story and each rerun asked for on the dashboard, in the background."""
    while True:
        for e in dash.episodes():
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
            start([sys.executable, "-m", "autopilot.sitcom.run", "--episode", e["episode_file"], "--out", str(out)],
                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if once:
            return
        sleep(every)


if __name__ == "__main__":
    d = Dashboard()
    if not d.on:
        sys.exit("DASHBOARD_URL and DASHBOARD_ENGINE_TOKEN are not set")
    if sys.argv[1:] == ["watch"]:
        watch(d)
    elif len(sys.argv) == 3 and sys.argv[1] == "story" and re.fullmatch(r"[A-Za-z0-9._-]{1,80}", sys.argv[2]):
        sys.exit(story(d, sys.argv[2]))
    else:
        sys.exit(__doc__)
