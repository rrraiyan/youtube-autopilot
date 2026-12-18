"""Tells the dashboard (Episodes page) what an episode run is doing, and starts reruns asked for there.

Settings, read from the environment or the project's .env file (never printed):
    DASHBOARD_URL           e.g. https://autopilot-dashboard.<account>.workers.dev
    DASHBOARD_ENGINE_TOKEN  the dashboard's ENGINE_TOKEN secret
Without them every call does nothing, so runs work the same with or without a dashboard.

    python -m autopilot.sitcom.dashboard watch     # on the PC: start reruns asked for on the dashboard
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


def watch(dash: Dashboard, every: int = 300, sleep=time.sleep, start=subprocess.Popen, once: bool = False):
    """Starts a fresh run for each rerun asked for on the dashboard, into out/<id>-r<n>."""
    while True:
        for e in dash.episodes():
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
    if sys.argv[1:] != ["watch"]:
        sys.exit(__doc__)
    d = Dashboard()
    if not d.on:
        sys.exit("DASHBOARD_URL and DASHBOARD_ENGINE_TOKEN are not set")
    watch(d)
