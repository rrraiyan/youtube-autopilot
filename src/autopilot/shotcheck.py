"""Free quality checks for 3D episodes: the plan before rendering, the frames after.

    python -m autopilot.shotcheck out/story3d/<episode>/shots.json            # plan check
    python -m autopilot.shotcheck out/story3d/<episode>/work/frames           # frame check (dark, frozen, jumps)

The plan check lists what makes an episode look lifeless: shots with nothing moving, no walking anywhere, no wide
opening shot, too many close-ups. story3d sends the list back to the planner once. The frame check reads rendered
PNGs: a dark frame, a shot that never moves, or a sudden jump between neighbouring frames (a cut-off or popping figure).
"""
import json
import sys
from pathlib import Path

BODY = ("walk_to", "turn_to", "point", "pick_up", "sit", "stand_up", "react")
TIGHT = ("close", "extreme_close")


def plan_problems(shots: list[dict]) -> list[str]:
    """Plain-words problems, each naming the shot number (1-based). [] means the plan looks alive enough."""
    out = []
    walks = 0
    for n, s in enumerate(shots, 1):
        acts = [a.get("do") for a in s.get("actions", []) if isinstance(a, dict)]
        walks += acts.count("walk_to")
        cam = s.get("camera", {}) if isinstance(s.get("camera"), dict) else {}
        if not any(a in BODY for a in acts):
            out.append(f"shot {n}: nothing moves (only {', '.join(sorted(set(a for a in acts if a))) or 'standing'}); "
                       "give a character a body action (walk_to, turn_to, point, pick_up, react)")
        if cam.get("move", "static") == "static" and s.get("seconds", 0) > 4.5:
            out.append(f"shot {n}: static camera for {s['seconds']:.0f} s; use a slow camera move")
    if shots:
        first = (shots[0].get("camera") or {}).get("framing")
        if first not in ("wide", "full"):
            out.append("shot 1: open with a wide or full shot so the viewer sees the place and the character")
    if len(shots) >= 4 and walks < max(1, len(shots) // 4):
        out.append(f"only {walks} walk(s) in {len(shots)} shots; characters should cross the room more often, "
                   "using full framing so the feet and the floor show")
    tight = sum(1 for s in shots if (s.get("camera") or {}).get("framing") in TIGHT)
    if shots and tight > 0.35 * len(shots):
        out.append(f"{tight} of {len(shots)} shots are close-ups; use at most about a third, the rest wide, full or medium")
    cast = {c.get("id") for s in shots for c in s.get("characters", []) if isinstance(c, dict)}
    if len(cast) >= 2 and not any(len(s.get("characters", [])) >= 2 for s in shots):
        out.append("two characters exist but never share a shot; put both in at least one shot")
    return out


def frame_stats(frames_root: Path) -> list[dict]:
    """Per shot folder (shotNN): {shot, line, flags: [(kind, message)]}; kind is dark, frozen, jump or missing."""
    import numpy as np
    from PIL import Image

    out = []
    for folder in sorted(Path(frames_root).glob("shot*")):
        n = int(folder.name[4:])
        files = sorted(folder.glob("frame_*.png"))
        if len(files) < 2:
            out.append({"shot": n, "line": f"{folder.name}: fewer than 2 frames", "flags": [("missing", "fewer than 2 frames")]})
            continue
        grey = [np.asarray(Image.open(f).convert("L").resize((96, 170)), dtype=np.float32) for f in files]
        bright = [g.mean() for g in grey]
        diffs = [float(np.abs(a - b).mean()) for a, b in zip(grey, grey[1:])]
        med, top = float(np.median(diffs)), max(diffs)
        flags = []
        if min(bright) < 12:
            flags.append(("dark", "a frame is almost black"))
        if np.mean(diffs) < 0.4:
            flags.append(("frozen", "almost no change between frames"))
        if top > max(6 * med, 6):
            flags.append(("jump", f"sudden jump at frame {files[diffs.index(top)].stem[-4:]} (x{top / max(med, 0.01):.0f} the usual change)"))
        line = (f"{folder.name}: {len(files)} frames, brightness {min(bright):.0f}-{max(bright):.0f}, motion {np.mean(diffs):.1f}, "
                + ("; ".join(m for _, m in flags) if flags else "ok"))
        out.append({"shot": n, "line": line, "flags": flags})
    return out


def frame_report(frames_root: Path) -> list[str]:
    """One line per shot folder: brightness, motion, biggest neighbour jump. Needs Pillow and numpy."""
    return [x["line"] for x in frame_stats(frames_root)]


def main(argv=None) -> int:
    path = Path((argv or sys.argv[1:])[0])
    if path.is_dir():
        print("\n".join(frame_report(path)))
        return 0
    problems = plan_problems(json.loads(path.read_text(encoding="utf-8"))["shots"])
    print("\n".join(problems) if problems else "plan looks alive")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
