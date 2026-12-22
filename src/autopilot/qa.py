"""Quality checks on a finished package, run before the owner watches it.

`check_package(folder)` returns plain-English Issues (check names start with "qa:"). `python -m autopilot.qa <folder>` prints them
and merges them into the package's issues.json (other issues are kept; an earlier qa run's entries are replaced). A check that
crashes becomes a "qa:skipped" issue; nothing here raises for a bad package.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

from autopilot.checks import ffmpeg_exe
from autopilot.models import Issue
from autopilot.reels import _numbers
from autopilot.timeline import END_CARD, split_sentences

LUFS_TARGET, LUFS_TOLERANCE, TRUE_PEAK_MAX = -14.0, 1.0, -1.5
HOLD_SLACK = 0.05  # frame snapping can make a capped shot a frame or two longer than the cap
ESTIMATE_SLACK = 0.4  # scene detection places a cut within about this much
MAX_PICTURE_USES = 2
SCENE_THRESHOLD = 0.3
PAN_LIMIT = 0.03  # share of the frame width per second; motion.MAX_PAN


STILL_TYPES = {".jpg", ".jpeg", ".png"}  # as render.STILLS: pictures; anything else is a video clip


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _videos(folder: Path) -> list[Path]:
    return [p for p in [folder / "video.mp4", *sorted(folder.glob("short_*.mp4")), *sorted(folder.glob("reel_*.mp4"))] if p.is_file()]


def _cap(name: str) -> float:
    from autopilot.pipeline import HOLD_LONG, HOLD_REEL
    return HOLD_REEL if name.startswith("reel_") else HOLD_LONG


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- ffmpeg ----------

def _ffmpeg(args: list) -> str:
    r = subprocess.run(
        [ffmpeg_exe(), "-nostdin", "-hide_banner", *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return r.stderr


def _duration(path: Path) -> float:
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", _ffmpeg(["-i", path]))
    if not m:
        raise RuntimeError(f"cannot read the length of {path.name}")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


LIT_LUMA = 40  # a pixel brighter than this (0-255) is lit: video black is 16, the darkest visible detail of a photo is above
DARK_PICTURE_MIN = 0.5  # % of the picture area that must be lit for a "black" stretch to count as a dark picture
# The picture area leaves out the burned-in captions (16:9: lower third; 9:16: about 55-85% down) and a reel's top badge, so
# words over a blank screen never make it look like a picture.
PICTURE_AREA = "crop=iw:if(gt(ih\\,iw)\\,ih*0.43\\,ih*0.68):0:if(gt(ih\\,iw)\\,ih*0.12\\,0)"


def _lit_share(path: Path, at: float) -> float | None:
    """% of the picture area that is lit in the frame at `at` s, or None when the frame cannot be read."""
    r = subprocess.run(
        [ffmpeg_exe(), "-nostdin", "-v", "error", "-ss", f"{at:.2f}", "-i", str(path), "-frames:v", "1",
         "-vf", f"scale=320:-2,{PICTURE_AREA}", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True)
    pixels = r.stdout
    if r.returncode or not pixels:
        return None
    return 100.0 * sum(1 for v in pixels if v > LIT_LUMA) / len(pixels)


def _dark_picture(path: Path, start: float, end: float) -> float | None:
    """When a stretch blackdetect called black is really a dark picture (a black-hole or night-sky photo is 98% dark, issue 6),
    the lowest lit share seen; else None. Three frames are read and every one must show real content in the picture area, so a
    blank screen with captions, a single bright speck or one stray frame stays black. A frame that cannot be read keeps it black."""
    shares = []
    for f in (0.25, 0.5, 0.75):
        try:
            share = _lit_share(path, start + (end - start) * f)
        except Exception:
            return None
        if share is None or share < DARK_PICTURE_MIN:
            return None
        shares.append(share)
    return min(shares)


def _scan(path: Path, scenes: bool) -> dict:
    """One ffmpeg pass over a small copy of the video: black stretches, frozen stretches and (when asked) scene cuts."""
    # black is judged on the picture area only, so burned-in captions over a blank shot cannot hide it
    black_f, freeze_f = f"{PICTURE_AREA},blackdetect=d=0.4:pix_th=0.1", "freezedetect=n=-60dB:d=2"
    if scenes:
        chain = (f"[0:v]scale=320:-2,split=3[a][b][c];[a]{black_f}[x];[b]{freeze_f}[z];"
                 f"[c]select='gt(scene,{SCENE_THRESHOLD})',showinfo[y]")
        args = ["-i", path, "-filter_complex", chain, "-map", "[x]", "-f", "null", "-", "-map", "[z]", "-f", "null", "-",
                "-map", "[y]", "-f", "null", "-"]
    else:
        chain = f"[0:v]scale=320:-2,split=2[a][b];[a]{black_f}[x];[b]{freeze_f}[z]"
        args = ["-i", path, "-filter_complex", chain, "-map", "[x]", "-f", "null", "-", "-map", "[z]", "-f", "null", "-"]
    err = _ffmpeg(args)
    length = _duration(path)
    black = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)]
    dark, really_black = [], []
    for a, b in black:
        share = _dark_picture(path, a, b)
        (dark.append((a, b, share)) if share is not None else really_black.append((a, b)))
    black = really_black
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", err)]
    frozen = [(s, ends[i] if i < len(ends) else length) for i, s in enumerate(starts)]
    cuts = sorted({float(x) for x in re.findall(r"pts_time:([\d.]+)", err)}) if scenes else []
    return {"black": black, "dark": dark, "frozen": frozen, "cuts": cuts, "length": length, "scenes": scenes}


# ---------- checks ----------

def _holds(name: str, shots: list[dict]) -> list[tuple[float, float]]:
    """(start, length) of every shot that is a held picture: data scenes are animated and the end card is deliberate."""
    return [(s["start"], s["end"] - s["start"]) for s in shots if s.get("kind") != "data" and not s.get("end_card")]


def check_holds(folder: Path, shots: dict | None, scans: dict) -> list[Issue]:
    out = []
    for video in _videos(folder):
        cap = _cap(video.name)
        if shots is not None and video.name in shots:
            holds, source, slack = _holds(video.name, shots[video.name]), "", HOLD_SLACK
        elif video.name in scans and scans[video.name]["scenes"]:
            cuts = [0.0, *scans[video.name]["cuts"], scans[video.name]["length"]]
            end = scans[video.name]["length"] - (0.0 if video.name == "video.mp4" else END_CARD)
            holds = [(a, b - a) for a, b in zip(cuts, cuts[1:]) if a < end]
            source, slack = " (estimate: cuts found by scene detection, a cut between two similar pictures can be missed)", ESTIMATE_SLACK
        else:
            continue
        if not holds:
            continue
        over = sorted((h for h in holds if h[1] > cap + slack), key=lambda h: -h[1])
        start, longest = max(holds, key=lambda h: h[1])
        if not over:
            out.append(Issue("qa:info", f"{video.name}: the longest hold is {longest:.1f} s at {_clock(start)}, inside the {cap:.1f} s cap{source}."))
        kind = "qa:info" if source else "qa:hold"  # scene detection misses cross-fade cuts, so an estimate is a hint, not a flag
        for at, length in over:
            out.append(Issue(kind, f"{video.name}: one picture stays on screen for {length:.1f} s from {_clock(at)} (the cap is {cap:.1f} s){source}."))
        if over:
            out.append(Issue(kind, f"{video.name}: the longest hold is {longest:.1f} s at {_clock(start)}; {len(over)} hold(s) are over the {cap:.1f} s cap{source}."))
    return out


def check_data_scenes(folder: Path, shots: dict | None) -> list[Issue]:
    """How many shots of each video are data scenes (graphics), from shots.json. Information only."""
    if shots is None:
        return []
    return [Issue("qa:info", f"{video}: {sum(s.get('kind') == 'data' for s in ss)} data scene(s) among {len(ss)} shots.") for video, ss in shots.items()]


def check_repeats(folder: Path, shots: dict | None) -> list[Issue]:
    if shots is None:
        return [Issue("qa:skipped", "Repeated pictures were not checked: this package has no shots.json (it was made before shots.json existed).")]
    out = []
    for video in _videos(folder):
        if video.name not in shots:
            continue
        seen: dict[str, list[float]] = {}
        previous = None
        for s in shots[video.name]:
            if s.get("end_card") or not s.get("picture"):
                previous = None
                continue
            if Path(s["picture"]).suffix.lower() in STILL_TYPES:  # a video clip's later parts are new footage, not a repeat
                seen.setdefault(s["picture"], []).append(s["start"])
            if s["picture"] == previous:
                out.append(Issue("qa:repeat", f"{video.name}: the same picture ({s['picture']}) shows twice in a row at {_clock(s['start'])}."))
            previous = s["picture"]
        for picture, times in sorted(seen.items(), key=lambda kv: -len(kv[1])):
            if len(times) > MAX_PICTURE_USES:
                where = ", ".join(_clock(t) for t in times[:6]) + (", ..." if len(times) > 6 else "")
                out.append(Issue("qa:repeat", f"{video.name}: picture {picture} is used {len(times)} times (more than {MAX_PICTURE_USES}), at {where}."))
    return out


def pan_share(move: str, seconds: float) -> float:
    """The quickest sideways drift of a depth move as a share of the frame width per second, from motion.py's own camera path."""
    from autopilot import motion
    steps = 200
    xs = [motion.camera(move, i / steps)[0] for i in range(steps + 1)]
    return max(abs(b - a) for a, b in zip(xs, xs[1:])) * steps / seconds * motion.MAX_DISP * motion.move_strength(seconds)


def check_pans(folder: Path, shots: dict | None) -> list[Issue]:
    from autopilot import motion  # loaded only when needed, like pan_share
    from autopilot.render import moves_file
    if shots is None:
        return [Issue("qa:skipped", "Pan speed was not checked: this package has no shots.json.")]
    missing = []
    for video, ss in shots.items():  # the moves render_window saved beside each video
        saved = _load(moves_file(folder / video))
        if not (isinstance(saved, list) and len(saved) == len(ss)):
            if not any(s.get("move") for s in ss):  # neither saved beside the video nor in shots.json
                missing.append(video)
        else:
            for s, m in zip(ss, saved):
                s.setdefault("move", None)
                s["move"] = s["move"] or m
    notes = [Issue("qa:skipped", f"{v}: pan speed was not checked: its camera moves were not saved.") for v in missing]
    known = [(v, s) for v, ss in shots.items() for s in ss if s.get("move") in motion.MOVES]  # the plain zoom's drift is capped where it is built
    if not known:
        return notes + [Issue("qa:info", "Pan speed: no shot used a depth move (plain zooms and video clips have their drift capped where they are built), or the package has no saved moves.")]
    out = []
    for video, s in known:
        length = s["end"] - s["start"]
        if length <= 0:
            continue
        share = pan_share(s["move"], length)
        if share > PAN_LIMIT + 1e-6:
            out.append(Issue("qa:pan", f"{video}: the picture drifts sideways at {share * 100:.1f}% of the frame width per second at {_clock(s['start'])} (the limit is {PAN_LIMIT * 100:.0f}%)."))
    return notes + out


def _on_screen(shots: dict | None, name: str, a: float, b: float) -> str:
    """' (on screen: ...)' naming the shots that overlap a stretch, so a black or dark stretch can be traced to its picture."""
    if not shots or name not in shots:
        return ""
    hit = [s for s in shots[name] if s.get("start", 0) < b and s.get("end", 0) > a]
    names = [f"{s.get('kind') or 'shot'} {Path(str(s.get('picture') or '')).name or '(no picture)'}" for s in hit[:3]]
    return f" (on screen: {', '.join(names)})" if names else ""


def check_frames(folder: Path, scans: dict, shots: dict | None = None) -> list[Issue]:
    out = []
    for name, scan in scans.items():
        deliberate = scan["length"] - END_CARD - 0.1 if name != "video.mp4" else scan["length"] + 1  # a Short's or reel's closing card
        for label, found in (("black", scan["black"]), ("frozen", scan["frozen"])):
            for a, b in found:
                if a >= deliberate:
                    continue
                what = "the screen is black" if label == "black" else "the picture is frozen"
                out.append(Issue(f"qa:{label}", f"{name}: {what} for {b - a:.1f} s from {_clock(a)}{_on_screen(shots, name, a, b)}."))
        for a, b, share in scan.get("dark", []):
            if a < deliberate:
                out.append(Issue("qa:info", f"{name}: very dark picture for {b - a:.1f} s from {_clock(a)} (only {share:.1f}% of it is lit); it is not counted as a black gap, but worth a glance{_on_screen(shots, name, a, b)}."))
    return out


def check_loudness(folder: Path) -> list[Issue]:
    from autopilot.pipeline import measure_loudness
    out = []
    for video in _videos(folder):
        lufs, peak = measure_loudness(video)
        if abs(lufs - LUFS_TARGET) > LUFS_TOLERANCE:
            out.append(Issue("qa:loudness", f"{video.name}: the sound is {lufs:.1f} LUFS; YouTube plays at {LUFS_TARGET:.0f} (allowed {LUFS_TARGET - LUFS_TOLERANCE:.0f} to {LUFS_TARGET + LUFS_TOLERANCE:.0f})."))
        if peak > TRUE_PEAK_MAX:
            out.append(Issue("qa:loudness", f"{video.name}: the loudest peak is {peak:.1f} dBTP, above the {TRUE_PEAK_MAX} dBTP limit, so it may distort."))
    return out


def check_numbers(folder: Path, length: float | None) -> list[Issue]:
    script, files = _load(folder / "script.json"), sorted((folder / "sources").glob("*.txt"))
    if not isinstance(script, dict) or not files:
        return [Issue("qa:skipped", "Narration numbers were not checked: script.json or the sources folder is missing.")]
    known: set[str] = set()
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        known |= _numbers(text.split("\n", 1)[1] if "\n" in text else text)  # the first line is the address, not a fact
    sentences = [s for sec in script.get("sections", []) for s in split_sentences(sec.get("narration", ""))]
    total = sum(len(s) for s in sentences) or 1
    out, done = [], 0
    for s in sentences:
        unsupported = _numbers(s) - known
        if unsupported:
            when = f" (about {_clock(length * done / total)} in the video)" if length else ""
            out.append(Issue("qa:number", f"No source has the number {', '.join(sorted(unsupported, key=lambda x: (len(x), x)))}{when}: \"{s}\""))
        done += len(s)
    return out


def check_package(folder: Path) -> list[Issue]:
    """Every quality problem found in the package, in plain English. Never raises."""
    folder, issues = Path(folder), []
    shots = _load(folder / "shots.json")
    if not isinstance(shots, dict):
        shots = None
    scans: dict[str, dict] = {}

    def run(label: str, fn, *args):
        try:
            return fn(*args)
        except Exception as e:
            issues.append(Issue("qa:skipped", f"The {label} check could not run ({type(e).__name__}: {e})."))
            return None

    for video in _videos(folder):
        scan = run(f"black and frozen frames of {video.name}", _scan, video, shots is None or video.name not in shots)
        if scan is not None:
            scans[video.name] = scan
    for fn, label, args in (
        (check_holds, "hold length", (folder, shots, scans)), (check_repeats, "repeated pictures", (folder, shots)),
        (check_data_scenes, "data scenes", (folder, shots)),
        (check_pans, "pan speed", (folder, shots)), (check_frames, "black and frozen frames", (folder, scans, shots)),
        (check_loudness, "loudness", (folder,)),
    ):
        issues += run(label, fn, *args) or []
    length = scans["video.mp4"]["length"] if "video.mp4" in scans else None
    issues += run("narration numbers", check_numbers, folder, length) or []
    if shots is None and scans:
        issues.insert(0, Issue("qa:info", "This package has no shots.json, so hold lengths are estimated from the video and repeats and pan speed are skipped."))
    return issues


def write_issues(folder: Path, found: list[Issue]) -> None:
    """Merge into issues.json: every other issue stays, an earlier qa run's entries are replaced."""
    path = Path(folder) / "issues.json"
    current = _load(path)
    kept = [i for i in current if not str(i.get("check", "")).startswith("qa:")] if isinstance(current, list) else []
    path.write_text(json.dumps([*kept, *map(asdict, found)], indent=2, ensure_ascii=False), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot.qa", description="Check a finished video package for quality problems.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--no-write", action="store_true", help="only print; leave issues.json alone")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        print(f"Package folder not found: {args.folder}", file=sys.stderr)
        return 2
    started = time.monotonic()
    found = check_package(args.folder)
    for i in found:
        print(f"{i.check}: {i.detail}")
    counts: dict[str, int] = {}
    for i in found:
        counts[i.check] = counts.get(i.check, 0) + 1
    print(f"\n{len(found)} note(s): " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) + f" ({time.monotonic() - started:.0f} s)")
    if not args.no_write:
        write_issues(args.folder, found)
        print(f"Written to {args.folder / 'issues.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
