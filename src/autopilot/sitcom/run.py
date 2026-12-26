"""One episode from script to video, unattended: logic check and direction (Claude), voices (Gemini, retried through
quota stops), then the render. Safe to stop and start again: every finished step is kept.

    python -m autopilot.sitcom.run --episode series/bangla-comedy/episodes/ep02.json --out out/ep02

Log: <out>/run.log. Finished when <out>/DONE exists. Extra arguments after -- go to the voice step, for example
    ... -- --model gemini-3.8-flash-lite-tts
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from autopilot import trace

SHOW = "series/bangla-comedy"
CUT_ERRORS = ("listener", "no pause near", "cut looks wrong", "pauses for", "came out silent", "spoken before", "not in the script")
MAX_RERECORDS = 2  # a recording that keeps cutting badly will not fix itself: stop rather than spend the allowance


class Runner:
    def __init__(self, episode: Path, out: Path, extra: list[str], sleep=time.sleep, dashboard=None, show: str = SHOW,
                 painter=None):
        from autopilot.sitcom.dashboard import Dashboard
        self.episode, self.out, self.extra, self._sleep = episode, out, extra, sleep
        self.show_dir, self._painter = Path(show), painter
        self.cast_path, self.bible_path = str(self.show_dir / "cast.json"), str(self.show_dir / "bible.md")
        self.dash = dashboard if dashboard is not None else Dashboard()
        self.voices, self.log_path, self.ready = out / "voices", out / "run.log", out / "ready.json"

    def log(self, msg: str):
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%d %b %H:%M}] {msg}\n")
        self.tell(msg)
        trace.note(msg)

    def tell(self, msg: str, **extra):
        """Passes the line to the dashboard's Episodes page; does nothing when no dashboard is set."""
        from autopilot.sitcom.dashboard import stage_of
        stage, status = stage_of(msg)
        report = self.out / "logic-report.md"
        if stage in ("voices", "render", "done") or "not voicing" in msg:
            extra.setdefault("logic_report", report.read_text(encoding="utf-8") if report.exists() else None)
        self.dash.report(self.out.name, stage=stage, status=status, detail=msg, log_append=msg, **extra)

    def run(self, args: list[str]) -> tuple[int, str]:
        # the project's own Python, not "uv run": that re-syncs packages and failed overnight on 18 December 2026
        with self.log_path.open("a", encoding="utf-8") as f:
            r = subprocess.run([sys.executable, "-m", *args], stdout=f, stderr=subprocess.STDOUT)
        return r.returncode, self.log_path.read_text(encoding="utf-8")[-1500:]

    def prepare_step(self) -> bool:
        for attempt in range(1, 6):
            code, tail = self.run(["autopilot.sitcom.prepare", "--episode", str(self.episode), "--bible", self.bible_path,
                                   "--cast", self.cast_path, "--out", str(self.out)])
            if code == 0:
                return True
            if "prepare: STOPPED" in tail:
                self.log("prepare: major story holes left; not voicing (see logic-report.md)")
                return False
            if "Not logged in" in tail or "not found" in tail:
                self.log("prepare: the claude tool is not signed in or not found (see docs/claude-sign-in.md); stopping")
                return False
            if "is not in the cast file" in tail:  # asking again cannot help
                self.log("prepare: the script uses someone who has no drawing or voice; stopping")
                return False
            if attempt < 5:
                self.log(f"prepare: failed (attempt {attempt}); trying again in 5 min")
                self._sleep(300)
        self.log("prepare: failed 5 times; stopping")
        return False

    def unfinished_recording(self) -> Path | None:
        """The recording whose lines are not all cut yet, if it was already made."""
        from autopilot.sitcom import voices
        ep = json.loads(self.ready.read_text(encoding="utf-8"))
        cast = json.loads(Path(self.cast_path).read_text(encoding="utf-8"))
        lines = [ln for sc in ep["scenes"] for ln in sc["lines"]]
        keys = [voices.character(cast, ln["who"]) for ln in lines]
        for key, mine, whole in voices.batches(keys, self.voices):
            voice = cast["characters"][key]["voice"]
            if any(not voices.line_path(self.voices, n, key, lines[n]["text"], voice).exists() for n in mine) and whole.exists():
                return whole
        return None

    def voices_step(self) -> bool:
        cut_fails = rerecords = 0
        failing = None
        for attempt in range(1, 200):
            code, tail = self.run(["autopilot.sitcom.voices", "--batch", "--episode", str(self.ready), "--cast", self.cast_path,
                                   "--out", str(self.voices), *self.extra])
            if code == 0:
                self.log("voices: all lines ready")
                return True
            error = [ln for ln in tail.splitlines() if "Error" in ln][-1:] or [""]
            if "HTTP" not in error[0] and any(e in error[0] for e in CUT_ERRORS):  # a busy server is not a bad cut
                whole = self.unfinished_recording()
                if whole != failing:  # count failures per recording, not across characters
                    failing, cut_fails = whole, 0
                cut_fails += 1
                self.log(f"voices: a cut failed ({cut_fails} in a row for {whole.name if whole else '?'}); asking again")
                if cut_fails >= 3:
                    if rerecords >= MAX_RERECORDS:
                        self.log("voices: cuts keep failing after re-recording; stopping so the allowance is not wasted")
                        return False
                    if whole:
                        self.log(f"voices: re-recording {whole.name}")
                        whole.unlink()
                        rerecords += 1
                    cut_fails = 0
                self._sleep(120)
                continue
            wait = 300 if "503" in tail or "imeout" in tail else 1200
            self.log(f"voices: stopped (attempt {attempt}); waiting {wait // 60} min. "
                     "Gemini's daily allowance resets at 14:00 Dhaka time")
            self._sleep(wait)
        self.log("voices: gave up after many attempts")
        return False

    def paint_step(self) -> bool:
        """Painted shows: paint any character face or place this episode needs that does not exist yet."""
        from autopilot.shows import paint
        from autopilot.shows.show import load
        show = load(self.show_dir)
        if show.art != "painted":
            return True
        ep = json.loads(self.ready.read_text(encoding="utf-8"))
        cast = json.loads(Path(self.cast_path).read_text(encoding="utf-8"))
        places = places_in_bible(Path(self.bible_path).read_text(encoding="utf-8"))
        painter = self._painter or paint.Painter()
        for attempt in range(1, 30):
            try:
                for key, c in cast["characters"].items():
                    paint.paint_character(painter, self.show_dir, key, c.get("look", c.get("style", key)), show.look,
                                          show.faces, log=self.log)
                for sc in ep["scenes"]:
                    paint.paint_place(painter, self.show_dir, sc["place"], places.get(sc["place"], sc["place"].replace("_", " ")),
                                      show.look, log=self.log)
                return True
            except paint.PaintError as e:
                self.log(f"paint: {e}; waiting 60 min (attempt {attempt})" if "allowance" in str(e) else f"paint: {e}; waiting 5 min")
                self._sleep(3600 if "allowance" in str(e) else 300)
        self.log("paint: gave up")
        return False

    def shorts_step(self) -> str:
        """3 to 5 Shorts from the finished episode. Their failure never holds the episode back."""
        self.log("shorts: picking the best moments and drawing them")
        for attempt in (1, 2):
            code, _ = self.run(["autopilot.sitcom.shorts", "--episode", str(self.ready), "--show", str(self.show_dir),
                                "--voices", str(self.voices), "--out", str(self.out)])
            if code == 0:
                return "its Shorts are ready too"
            if attempt == 1:
                self._sleep(300)
        return "its Shorts could not be finished (see the log)"

    def main(self) -> int:
        from autopilot import alive
        trace.start(f"e:{self.out.name}")
        self.out.mkdir(parents=True, exist_ok=True)
        if not alive.hold(alive.marker(self.out)):
            print(f"{self.out} is already running in another process", flush=True)
            return 1
        try:
            title = json.loads(self.episode.read_text(encoding="utf-8")).get("title", "")
        except (OSError, ValueError):
            title = ""
        self.dash.report(self.out.name, title=title, series=self.show_dir.name,
                         episode_file=self.episode.as_posix())
        self.log("run started")
        if not self.prepare_step() or not self.voices_step():
            return 1
        if not self.paint_step():
            return 1
        with trace.work("Draw the episode") as drawn:
            code, tail = self.run(["autopilot.sitcom.animate", "--episode", str(self.ready), "--cast", self.cast_path,
                                   "--places", str(self.show_dir / "places"), "--voices", str(self.voices),
                                   "--out", str(self.out), "--only", "episode"])
            drawn.update(ok=code == 0, error="" if code == 0 else tail)
        if code != 0:
            self.log("render: FAILED, see the lines above")
            return 1
        shorts = self.shorts_step()
        (self.out / "DONE").write_text(datetime.now().isoformat(), encoding="utf-8")
        self.log(f"render: the episode is ready in {self.out}; {shorts}")
        return 0


def places_in_bible(bible: str) -> dict[str, str]:
    """'- **name**: description' lines under '## Places'."""
    import re
    part = bible.split("## Places", 1)[-1].split("\n## ", 1)[0] if "## Places" in bible else ""
    return {m.group(1).strip().lower(): m.group(2).strip() for m in re.finditer(r"\*\*([^*]+)\*\*\s*[:\-]\s*(.+)", part)}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    ap = argparse.ArgumentParser(prog="autopilot.sitcom.run")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--show", default=SHOW, help="the show's folder (series/<name>)")
    a = ap.parse_args(argv[: argv.index("--")] if "--" in argv else argv)
    return Runner(a.episode, a.out, extra, show=a.show).main()


if __name__ == "__main__":
    sys.exit(main())
