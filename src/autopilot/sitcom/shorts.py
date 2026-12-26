"""3 to 5 vertical Shorts from a finished episode. Claude picks the moments from the recorded lines and their real timing
(the script's own "reels" were guessed before any voice existed), and writes each one's on-screen hook, title and
description, plus the episode's own. Each Short is redrawn in 9:16 from the scene, not cropped, with captions.

    python -m autopilot.sitcom.shorts --episode out/<run>/ready.json --show series/<show> --voices out/<run>/voices --out out/<run>

Choices are kept in shorts.json, so running again (Continue) asks and draws only what is missing.
"""
import argparse
import base64
import hashlib
import json
import subprocess
import sys
import wave
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from autopilot import trace
from autopilot.checks import ffmpeg_exe
from autopilot.sitcom import animate

SHORTEST, LONGEST, TAIL = 15, 58, 0.6  # seconds
HOOK_SECONDS = 3.5
DRAWING = 3  # raise it when the look of a Short changes, so old ones are drawn again
WORKERS = 3  # Shorts drawn at the same time
PREVIEW_MAX = 1_300_000  # bytes: a small copy the dashboard's database can hold (2 MB a row)

PROMPT = """You choose the YouTube Shorts for one episode of "{name}", a {genre} web series, and write the texts they are
posted with. A viewer meets each Short with no context: it must grab in the first 3 seconds and pay off at the end.

THE RECORDED LINES (number, start-end in seconds, speaker: text):
{lines}

Pick {low} to {high} Shorts, best first. Each is a run of whole lines from one scene, {shortest} to {longest} seconds long,
and no line is in two Shorts. Prefer an opening line that starts a conflict or a surprise, a clear turn, and an ending on
{engine}. Leave out a stretch that needs an earlier scene to make sense.

Texts, in {speech}:
- "headline": the hook on screen for the first seconds, at most 6 words, no emoji; it must not give away the ending;
- "title": at most 70 characters, true to what happens;
- "description": 1 or 2 sentences;
- "tags": 3 to 6 hashtags without #, letters and digits only.
Also a title and description for the full episode.
Answer as JSON only: {{"episode": {{"title": "", "description": "", "tags": []}}, "shorts": [{{"from_line": 0, "to_line": 0,
"headline": "", "title": "", "description": "", "tags": [], "why": "<plain English, one line: why this works alone>"}}]}}"""


def timed(lines: list, wavs: list[Path]) -> None:
    """Sets each line's start and end exactly as animate.join_voices does, without writing the audio again."""
    t = 0.0
    for ln, w in zip(lines, wavs):
        with wave.open(str(w)) as f:
            ln.start, ln.end = t, t + f.getnframes() / f.getframerate()
        t = ln.end + ln.gap


def how_many(total: float) -> tuple[int, int]:
    high = max(1, min(5, int(total // 25)))
    return 1 if total <= 100 else min(3, high), high  # a one-situation episode may hold only one moment that stands alone


def _texts(x: dict, where: str) -> list[str]:
    p = []
    if not str(x.get("title", "")).strip() or len(str(x.get("title"))) > 95:
        p.append(f"{where}: a title of at most 70 characters")
    if not str(x.get("description", "")).strip():
        p.append(f"{where}: no description")
    tags = x.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) and t.strip() and not set(t) & set(" #<>") for t in tags):
        p.append(f"{where}: tags must be a list of words without # or spaces")
    return p


def check(answer, lines: list, low: int, high: int) -> list[str]:
    if not isinstance(answer, dict) or not isinstance(answer.get("shorts"), list) or not isinstance(answer.get("episode"), dict):
        return ["answer with an object holding episode and shorts"]
    p, used = _texts(answer["episode"], "episode"), set()
    if not low <= len(answer["shorts"]) <= high:
        p.append(f"give {low} to {high} shorts")
    for i, s in enumerate(answer["shorts"], 1):
        a, b = (s.get("from_line"), s.get("to_line")) if isinstance(s, dict) else (None, None)
        if type(a) is not int or type(b) is not int or not 0 <= a <= b < len(lines):
            p.append(f"short {i} does not point at real lines")
            continue
        seconds = lines[b].end + lines[b].pause - lines[a].start
        if not SHORTEST <= seconds <= LONGEST:
            p.append(f"short {i} lasts {seconds:.0f} s; it must last {SHORTEST} to {LONGEST} s")
        if lines[a].scene != lines[b].scene:
            p.append(f"short {i} crosses two scenes")
        if used & set(range(a, b + 1)):
            p.append(f"short {i} shares lines with another short")
        used |= set(range(a, b + 1))
        if not 1 <= len(str(s.get("headline", "")).split()) <= 7:
            p.append(f"short {i}: a headline of 1 to 6 words")
        p += _texts(s, f"short {i}")
    return p


def digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def choose(llm, show, lines: list, out: Path) -> dict:
    """Claude's choice for exactly these recordings; asked once and kept in shorts.json."""
    from autopilot.writers_room import ask_json
    keep = out / "shorts.json"
    listed = "\n".join(f"{ln.n}, {ln.start:.1f}-{ln.end:.1f}, scene {ln.scene + 1}, {ln.who}: {ln.text}" for ln in lines)
    stamp = digest(PROMPT, listed)
    if keep.exists():
        old = json.loads(keep.read_text(encoding="utf-8"))
        if old.get("stamp") == stamp:
            return old
    low, high = how_many(lines[-1].end)
    g = show.profile
    answer = ask_json(llm, PROMPT.format(name=show.name, genre=g["label"].lower(), engine=g["engine"], speech=show.speech, lines=listed,
                                         low=low, high=high, shortest=SHORTEST, longest=LONGEST),
                      lambda a: check(a, lines, low, high))
    chosen = {"stamp": stamp, "episode": answer["episode"], "shorts": answer["shorts"]}
    save(out, chosen)
    return chosen


def save(out: Path, chosen: dict) -> None:
    (out / "shorts.json").write_text(json.dumps(chosen, ensure_ascii=False, indent=1), encoding="utf-8")


def _ffmpeg(*args) -> None:
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", *map(str, args)], check=True)


def preview(video: Path) -> bytes:
    """A small copy to watch on the dashboard, under PREVIEW_MAX."""
    small = video.with_suffix(".preview.mp4")
    try:
        for height, crf in ((854, 30), (640, 33), (480, 37)):
            _ffmpeg("-i", video, "-vf", f"scale=-2:{height}", "-c:v", "libx264", "-crf", crf, "-preset", "slow", "-r", 24, "-c:a", "aac",
                    "-b:a", "48k", "-ac", 1, "-movflags", "+faststart", small)
            if small.stat().st_size <= PREVIEW_MAX:
                return small.read_bytes()
    finally:
        small.unlink(missing_ok=True)
    return b""


def cover(video: Path) -> str:
    from autopilot.sitcom.dashboard import thumbnail
    still = video.with_suffix(".cover.jpg")
    try:
        _ffmpeg("-ss", 1.5, "-i", video, "-frames:v", 1, still)
        return thumbnail(still, 480)
    finally:
        still.unlink(missing_ok=True)


def send(dash, run_id: str, out: Path, chosen: dict) -> bool:
    """Every Short with its texts, cover and preview; False when the dashboard did not take them all."""
    if not dash.on:
        return True
    ok = True
    for n, s in enumerate(chosen["shorts"], 1):
        video = out / f"short {n}.mp4"
        body = {k: s[k] for k in ("title", "description", "tags", "headline", "why") if k in s}
        body |= {"seconds": s["seconds"], "stamp": s["drawn"], "file": video.as_posix(), "cover": cover(video),
                 "preview": base64.b64encode(preview(video)).decode()}
        ok = dash._call(f"/api/episodes/{run_id}/shorts/{n}", body, timeout=120) is not None and ok
    done = dash._call(f"/api/episodes/{run_id}/shorts", {"count": len(chosen["shorts"]), "episode": chosen["episode"]})
    return ok and done is not None


def draw(ep, cast, places, lines, loud, audio, start, end, video: Path, headline: str) -> None:
    """One Short, in its own process. Drawn under another name first, so a half-made file is never taken for a finished one."""
    anim = animate.Animator(ep, cast, places, lines, loud, (1080, 1920))
    part = video.with_name(f"{video.stem}.part.mp4")
    animate.render(anim, audio, start, end, part, headline=headline, headline_for=HOOK_SECONDS)
    part.replace(video)
    part.with_suffix(".ass").unlink(missing_ok=True)


def main(argv=None, llm=None, dash=None) -> int:
    from autopilot.shows.show import load
    ap = argparse.ArgumentParser(prog="autopilot.sitcom.shorts")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--show", type=Path, required=True)
    ap.add_argument("--voices", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    show = load(a.show)
    ep = json.loads(a.episode.read_text(encoding="utf-8"))
    cast = json.loads(show.cast.read_text(encoding="utf-8"))
    lines = animate.load_lines(ep, cast)
    wavs = [sorted(a.voices.glob(f"{ln.n:02d}_*.wav"))[-1] for ln in lines]
    timed(lines, wavs)
    if llm is None:
        from autopilot import choices
        llm = choices.chain("show.shorts")
    chosen = choose(llm, show, lines, a.out)
    audio, jobs = a.out / "episode.wav", []
    for n, s in enumerate(chosen["shorts"], 1):
        start, end = lines[s["from_line"]].start, lines[s["to_line"]].end + lines[s["to_line"]].pause + TAIL
        video, key = a.out / f"short {n}.mp4", digest(DRAWING, chosen["stamp"], s["from_line"], s["to_line"], s["headline"])
        if video.exists() and s.get("drawn") == key:
            continue
        # the tail must not let the next line's first sound in
        nxt = s["to_line"] + 1
        end = min(end, lines[nxt].start) if nxt < len(lines) else end
        jobs.append((s, key, start, end, video))
    if jobs:
        loud = animate.join_voices(lines, wavs, audio)
        with trace.work(f"Draw {len(jobs)} Short(s)"), ProcessPoolExecutor(min(WORKERS, len(jobs))) as pool:
            made = {pool.submit(draw, ep, cast, show.places, lines, loud, audio, start, end, video, s["headline"]): (s, key, start, end)
                    for s, key, start, end, video in jobs}
            for done in as_completed(made):
                done.result()
                s, key, start, end = made[done]
                s["drawn"], s["seconds"] = key, round(end - start, 1)
                save(a.out, chosen)
    if dash is None:
        from autopilot.sitcom.dashboard import Dashboard
        dash = Dashboard()
    if not send(dash, a.out.name, a.out, chosen):
        print("shorts: made, but the dashboard did not take them all", flush=True)
        return 2
    print(f"shorts: {len(chosen['shorts'])} ready", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
