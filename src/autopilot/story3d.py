"""Story episodes rendered as real 3D animation (Blender) instead of AI stills.

    python -m autopilot.story3d --premise "..."                  # write, voice, plan, render, assemble
    python -m autopilot.story3d --script out/story3d/ep1-x/script.json   # re-render a written episode
    python -m autopilot.story3d ... --scale 40 --step 2           # faster: smaller frames, animation on twos
    python -m autopilot.story3d ... --cloud                       # render the shots on Modal, all at once

The episode writer, voice, timing and captions are story mode's own (autopilot.story); only the pictures change:
1. The voice is recorded first, so every beat's length is known.
2. One cheap AI call turns the beats into 3D shot lists (set, marks, who does what, mood, camera) using only the
   sets, marks, characters and actions the 3D system has (blender/anim3d/catalogue.json). Every shot is checked with
   anim3d/spec.validate; a shot that fails gets a safe stand-in (the characters at their marks, in the beat's mood).
3. Blender renders every shot in one process (blender/render_shot.py with an episode file).
4. The clips, the narration, karaoke captions, the hook line and "A or B? Comment below" become episode.mp4.
Free: Gemini free tier for writing and planning, Kokoro or Gemini voice, Blender. Nothing is uploaded.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from autopilot.captions import karaoke_ass
from autopilot.checks import ffmpeg_exe
from autopilot.llm import GeminiLLM
from autopilot.profile import PROFILES, load_profile
from autopilot import cast, fixer, shotcheck
from autopilot.render import Shot, render_window
from autopilot.story_images import VISION_MODEL
from autopilot.story import (CTA_SECONDS, HOOK_SECONDS, WRITER_MODEL, add_title_cards, join_wavs, load_env, load_series,
                             make_voice, narrate, normalise, slug, split_sentences, timeline, write_episode)

ROOT = Path(__file__).resolve().parents[2]
BLENDER_DIR = ROOT / "blender"
sys.path.insert(0, str(BLENDER_DIR))
from anim3d import spec as shotspec  # noqa: E402  (plain Python, no Blender needed)

CATALOGUE = BLENDER_DIR / "anim3d" / "catalogue.json"
FPS = 24
BLENDER_DEFAULT = r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"

SET_WORDS = {
    "kitchen": ("kitchen", "stove", "table", "chair", "supper", "tea", "meal", "shelf", "jar"),
    "stairs": ("stair", "staircase", "steps", "bell", "rope", "outside door", "bottom", "shaft", "climb"),
    "lamp_room": ("lamp", "lens", "light room", "lamp room", "top", "logbook", "desk", "beam", "gallery"),
}
MOOD_WORDS = {
    "scared": ("scared", "fear", "terrified", "afraid", "dread"), "surprised": ("surprise", "shock", "sudden", "gasp", "startle"),
    "worried": ("worried", "uneasy", "tense", "anxious", "eerie", "nervous"), "curious": ("curious", "wonder", "puzzled", "strange"),
    "sad": ("sad", "grief", "lonely", "loss"), "happy": ("warm", "happy", "relief", "smile", "cosy", "cozy"),
    "angry": ("angry", "furious", "stern"),
}


# ---------- what the 3D system knows ----------

def blender_exe() -> str:
    return os.environ.get("BLENDER") or shutil.which("blender") or BLENDER_DEFAULT


def catalogue() -> dict:
    if not CATALOGUE.is_file():
        subprocess.run([blender_exe(), "-b", "--factory-startup", "--python", str(BLENDER_DIR / "catalogue.py"), "--", str(CATALOGUE)],
                       check=True, capture_output=True)
    cat = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    from anim3d import recipes  # characters made from recipes are known without re-running Blender
    cat["characters"] = sorted(set(cat["characters"]) | set(recipes.load_cast()))
    return cat


def cast_ids(series: dict, known: list[str]) -> dict[str, str]:
    """Series character name -> 3D character id (lower-case name), only for those the 3D system has."""
    return {c["name"]: c["name"].lower() for c in series["characters"] if c["name"].lower() in known}


# ---------- planning: beats -> shot lists ----------

def _words(text: str, table: dict) -> str | None:
    t = text.lower()
    return next((key for key, words in table.items() if any(w in t for w in words)), None)


def fallback_shot(beat: dict, seconds: float, ids: dict[str, str], cat: dict, prev_set: str | None) -> dict:
    """A safe shot when the planner's one fails its checks: the beat's characters at marks, in the beat's mood."""
    s = beat.get("shot", {})
    text = " ".join(str(s.get(k, "")) for k in ("setting", "action", "mood")) + " " + beat.get("narration", "")
    set_name = _words(text, SET_WORDS) or prev_set or "lamp_room"
    marks = [m for m in cat["sets"][set_name] if m != "camera_front"]
    who = [ids[n] for n in s.get("characters", []) if n in ids][:2] or [next(iter(ids.values()))]
    mood = _words(text, MOOD_WORDS) or "calm"
    cast = [{"id": c, "at": marks[(i * 2 + 1) % len(marks)], "facing": "camera", "mood": mood} for i, c in enumerate(who)]
    actions = [{"who": who[0], "do": "look_at", "target": who[1] if len(who) > 1 else "camera",
                "start": 0.2, "end": max(0.5, seconds - 0.2)}] if seconds > 1 else []
    framing = s.get("framing", "medium") if s.get("framing") in shotspec.FRAMINGS else "medium"
    return {"set": set_name, "seconds": round(seconds, 3), "fps": FPS, "size": [1080, 1920], "characters": cast,
            "actions": actions, "camera": {"move": "push_in" if framing != "wide" else "static", "subject": who[0],
                                           "framing": framing, "angle": "front"}, "events": []}


PLAN_PROMPT = """You are the director of a short animated episode made with a 3D animation system. Turn each beat into one
3D shot. Use ONLY the sets, marks, characters, actions, moods, reactions, camera moves, framings, angles and events
listed here; anything else cannot be rendered.

SETS AND THEIR MARKS (named spots where characters can stand or walk to):
{sets}
CHARACTERS: {chars}
ACTIONS (what a character does over a time span): {actions}
MOODS: {moods}    REACTIONS (for "react"): {reactions}
CAMERA moves: {moves}; framings: {framings}; angles: {angles}
EVENTS: {events}
PROPS (story objects that can be shown at a mark): {props}

Rules:
- One shot per beat, in order. Each shot's "seconds" is given below; all times are seconds from the start of that shot.
- A character must start at a mark ("at") of that shot's set. Targets are marks, other characters in the shot, or "camera".
- Keep the story readable: a character who walks in one shot should be at the walk's target at the start of the next
  shot in the same set. Vary the camera: no more than two shots in a row with the same framing.
- One body action (walk_to, turn_to, sit, stand_up, point, pick_up) at a time per character; mood, look_at, nod,
  shake_head and react may overlap them. Walks need about 1 second per metre: keep walk spans at least 2 seconds.
- When the narration mentions an object (a logbook, a key, a letter, a lantern...), show it with "props" at a mark
  where it makes sense (on the table or desk, by the door), and let a character look at it, point at it or pick it up.
- Use "events" for lightning, a lamp flicker, a door slam or a wind gust when the narration calls for them.
- Shots with no character in the beat still need one character (put them at a mark, looking at the thing).
- Make it feel directed, not like standing figures:
  * EVERY shot needs at least one body action (walk_to, turn_to, point, pick_up, react), not only idle or look_at. In a
    shot longer than 5 seconds use two actions one after the other (for example turn_to, then walk_to).
  * Walk at least once every 3 or 4 shots; use framing "full" or "wide" for walks so the feet and the floor show.
  * Open the episode with a "wide" shot of the place. Use close and extreme_close for at most a third of the shots.
  * Use a slow camera move (push_in, pull_out, pan_follow, dolly_left, dolly_right) in nearly every shot; "static" only
    for very short shots.
  * When the story has two characters, put both in the shot whenever the narration involves both.

BEATS:
{beats}

Answer with JSON only: {{"shots": [ {{"set": "...", "seconds": <given>, "characters": [{{"id": "...", "at": "<mark>",
"facing": "camera", "mood": "calm"}}], "actions": [{{"who": "...", "do": "...", "target": "...", "value": "...",
"start": 0.0, "end": 1.0}}], "camera": {{"move": "...", "subject": "<character id>", "framing": "...", "angle": "..."}},
"events": [{{"type": "...", "at": 0.0}}], "props": [{{"kind": "...", "at": "<mark>"}}]}} ]}}"""


def plan_prompt(ep: dict, lengths: list[float], ids: dict[str, str], cat: dict) -> str:
    sets = "\n".join(f"- {name}: {', '.join(m for m in marks if m != 'camera_front')}" for name, marks in cat["sets"].items())
    beats = "\n".join(
        f"{i + 1}. seconds={lengths[i]:.2f} | narration: {b['narration']} | shot idea: {json.dumps(b.get('shot', {}), ensure_ascii=False)}"
        for i, b in enumerate(ep["beats"]))
    return PLAN_PROMPT.format(
        sets=sets, chars=", ".join(f"{v} ({k})" for k, v in ids.items()),
        actions="; ".join(f"{k}: {v}" for k, v in shotspec.ACTIONS.items()), moods=", ".join(shotspec.MOODS),
        reactions=", ".join(shotspec.REACTIONS), moves=", ".join(shotspec.MOVES), framings=", ".join(shotspec.FRAMINGS),
        angles=", ".join(shotspec.ANGLES), events=", ".join(shotspec.EVENTS), props=", ".join(shotspec.PROPS), beats=beats)


def _parse(answer: str) -> list:
    text = re.sub(r"^```\w*\s*|\s*```$", "", answer.strip())
    data = json.loads(text)
    return data["shots"] if isinstance(data, dict) else data


def fit_shot(shot: dict, seconds: float, marks: dict, ids: dict[str, str]) -> list[str]:
    """Fit a planned shot to its beat's real length (in place) and return its validation problems ([] = renderable)."""
    shot.update({"seconds": round(seconds, 3), "fps": FPS, "size": [1080, 1920]})
    for a in shot.get("actions", []):  # stretch or clip the planner's times into this beat's real length
        if isinstance(a, dict) and isinstance(a.get("end"), (int, float)):
            a["end"] = min(a["end"], seconds)
            a["start"] = min(a.get("start", 0), max(0.0, a["end"] - 0.3))
    shot["events"] = [e for e in shot.get("events", []) if isinstance(e, dict) and isinstance(e.get("at"), (int, float))
                      and 0 <= e["at"] < seconds]
    return shotspec.validate(shot, marks, {v: 1 for v in ids.values()})


def replan_shots(ep: dict, lengths: list[float], ids: dict[str, str], cat: dict, llm, shots: list[dict],
                 wanted: dict[int, list[str]]) -> dict[int, dict]:
    """Ask the planner to redo only the shots in `wanted` ({shot number: problems}); returns the ones that came back valid."""
    if llm is None or not wanted:
        return {}
    marks = {n: list(m) for n, m in cat["sets"].items()}
    parts = [f"Shot {n} (beat {n}). Problems to fix: " + "; ".join(p) + "\nCurrent shot: " + json.dumps(shots[n - 1]) for n, p in sorted(wanted.items())]
    prompt = (plan_prompt(ep, lengths, ids, cat) + "\n\nThe episode was already planned and rendered. Redo ONLY the shots below, fixing "
              "their problems and keeping the story, set, characters and length. Answer JSON only: "
              '{"shots": [{"beat": <shot number>, ...the same shot fields as above...}]}\n\n' + "\n\n".join(parts))
    try:
        answer = _parse(llm.complete(prompt))
    except Exception as e:
        print(f"re-plan failed ({type(e).__name__}); shots stay as they are", flush=True)
        return {}
    out = {}
    for item in answer:
        if not isinstance(item, dict) or item.get("beat") not in wanted:
            continue
        n = int(item.pop("beat"))
        if not fit_shot(item, lengths[n - 1], marks, ids):
            out[n] = item
    return out


def plan_shots(ep: dict, lengths: list[float], ids: dict[str, str], cat: dict, llm=None) -> tuple[list[dict], dict]:
    """One shot list per beat. Returns (shots, report): how many came from the planner and how many are stand-ins."""
    planned = []
    if llm is not None:
        try:
            prompt = plan_prompt(ep, lengths, ids, cat)
            planned = _parse(llm.complete(prompt))
            issues = shotcheck.plan_problems([p for p in planned if isinstance(p, dict)])
            if issues:  # one second try, telling the planner exactly what looked lifeless
                print(f"plan check: {len(issues)} problem(s); asking the planner to fix them", flush=True)
                note = "YOUR FIRST PLAN HAD THESE PROBLEMS. Fix every one and answer with the full JSON again:" + chr(10) + "- " + (chr(10) + "- ").join(issues)
                again = _parse(llm.complete(prompt + chr(10) * 2 + note + chr(10) * 2 + "FIRST PLAN:" + chr(10) + json.dumps({"shots": planned})))
                if len(again) == len(planned) and len(shotcheck.plan_problems([p for p in again if isinstance(p, dict)])) < len(issues):
                    planned = again
        except Exception as e:  # any planner failure: every shot falls back
            print(f"shot planner failed ({type(e).__name__}); using stand-in shots", flush=True)
    marks = {n: list(m) for n, m in cat["sets"].items()}
    shots, report, prev_set = [], {"planned": 0, "stand_ins": 0, "problems": []}, None
    for i, beat in enumerate(ep["beats"]):
        shot = planned[i] if i < len(planned) and isinstance(planned[i], dict) else None
        if shot is not None:
            problems = fit_shot(shot, lengths[i], marks, ids)
        if shot is None or problems:
            report["problems"].append({"beat": i + 1, "problems": problems if shot is not None else ["not planned"]})
            shot = fallback_shot(beat, lengths[i], ids, cat, prev_set)
            report["stand_ins"] += 1
        else:
            report["planned"] += 1
        prev_set = shot["set"]
        shots.append(shot)
    return shots, report


# ---------- rendering and assembly ----------

def render_shots_cloud(shots: list[dict], work: Path, scale: int, step: int, engine: str, samples: int) -> None:
    """Render every shot on Modal (cloud/blender_app.py::episode), all at once. Frames land in work/frames/shotNN."""
    frames_dir = work / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    listing = work / "cloud_shots.json"
    listing.write_text(json.dumps({"shots": shots}, indent=1), encoding="utf-8")
    uv = shutil.which("uv") or "uv"
    cmd = [uv, "run", "--with", "modal", "--with", "imageio-ffmpeg", "modal", "run", str(ROOT / "cloud" / "blender_app.py") + "::episode",
           "--shots", str(listing), "--frames-dir", str(frames_dir), "--scale", str(scale), "--step", str(step),
           "--engine", engine, "--samples", str(samples)]
    r = subprocess.run(cmd, cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"})
    if r.returncode:
        raise RuntimeError(f"the cloud render failed (exit {r.returncode}); run the same command again to resume")


def render_shots(shots: list[dict], work: Path, scale: int, step: int, engine: str, tries: int = 3, cloud: bool = False,
                 samples: int = 16, jobs: int = 1) -> list[Path]:
    """Render every shot (one Blender run per shot) and encode each as a clip of exactly its length.

    Blender can crash on this laptop's graphics driver; a crash loses only the frame in progress: the shot is run
    again, keeping the frames already on disk.
    """
    frames_dir = work / "frames"
    if cloud:
        render_shots_cloud(shots, work, scale, step, engine, samples)
    def one(n: int, shot: dict) -> None:
        folder = frames_dir / f"shot{n:02d}"
        spec_file = folder / "spec.json"
        folder.mkdir(parents=True, exist_ok=True)
        spec_file.write_text(json.dumps(shot, indent=1), encoding="utf-8")
        expected = len(range(1, int(round(shot["seconds"] * FPS)) + 1, max(1, step)))
        cmd = [blender_exe(), "-b", "--factory-startup", "--python", str(BLENDER_DIR / "render_shot.py"), "--",
               "--spec", str(spec_file), "--out", str(folder), "--scale", str(scale), "--step", str(step),
               "--engine", engine, "--samples", str(samples), "--skip-existing"]
        t0 = time.time()
        for attempt in range(1, tries + 1):
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            done = len(list(folder.glob("frame_*.png")))
            if done >= expected:
                break
            print(f"shot {n}: Blender stopped (exit {r.returncode}) at {done}/{expected} frames; try {attempt + 1}", flush=True)
            if "problems" in r.stdout:
                raise RuntimeError(r.stdout[-600:])
        else:
            raise RuntimeError(f"shot {n} did not finish after {tries} tries")
        print(f"SHOT {n}/{len(shots)} done in {time.time() - t0:.0f}s", flush=True)

    if not cloud:  # several Blender runs at once use more of the processor; shots are independent
        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            for f in [pool.submit(one, n, shot) for n, shot in enumerate(shots, 1)]:
                f.result()
    clips = []
    for n, shot in enumerate(shots, 1):
        folder = frames_dir / f"shot{n:02d}"
        clip = work / f"shot{n:02d}.mp4"
        pattern = sorted(folder.glob("frame_*.png"))
        listing = folder / "frames.txt"  # concat list: each rendered frame held for `step` frames
        listing.write_text("".join(f"file '{f.resolve().as_posix()}'\nduration {step / FPS:.6f}\n" for f in pattern)
                           + (f"file '{pattern[-1].resolve().as_posix()}'\n" if pattern else ""), encoding="utf-8")
        r = subprocess.run([ffmpeg_exe(), "-y", "-nostdin", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                            "-vf", f"scale=1080:1920:flags=lanczos,fps={FPS}", "-t", f"{shot['seconds']:.3f}",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(clip)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("encoding a shot failed: " + r.stderr[-300:])
        clips.append(clip)
    return clips


def make_episode(ep: dict, series: dict, profile, voice, out_dir: Path, cache: Path, llm, scale: int, step: int, engine: str,
                 cloud: bool = False, samples: int = 16, jobs: int = 1, fix_rounds: int = 0) -> dict:
    t0 = time.time()
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    cat = catalogue()
    designed = cast.design(series, cat["characters"], llm)  # new series characters get a 3D recipe automatically
    if designed["saved"] or designed["problems"]:
        print(f"cast designer: made {designed['saved']}, problems {designed['problems']}", flush=True)
        cat = catalogue()
    ids = cast_ids(series, cat["characters"])
    if not ids:
        raise RuntimeError("none of the series' characters exists in the 3D system")
    texts = [split_sentences(b["narration"]) for b in ep["beats"]]
    narr = narrate(voice, texts, work, cache / "voice")
    spoken, starts, paths, gaps, speech_end = timeline(narr, ep["beats"])
    total = speech_end + CTA_SECONDS
    ends = starts[1:] + [total]
    lengths = [b - a for a, b in zip(starts, ends)]
    raw, loud = work / "narration_raw.wav", work / "narration.wav"
    join_wavs(paths, gaps, raw)
    normalise(raw, loud)
    saved = out_dir / "shots.json"
    if saved.is_file() and [round(s["seconds"], 3) for s in json.loads(saved.read_text(encoding="utf-8"))["shots"]] == [round(x, 3) for x in lengths]:
        shots, report = json.loads(saved.read_text(encoding="utf-8"))["shots"], {"planned": "reused", "stand_ins": 0, "problems": []}
    else:
        shots, report = plan_shots(ep, lengths, ids, cat, llm)
    (out_dir / "shots.json").write_text(json.dumps({"shots": shots}, indent=1), encoding="utf-8")
    print(f"planned {report['planned']} shots, {report['stand_ins']} stand-ins", flush=True)
    t_render = time.time()
    clips = render_shots(shots, work, scale, step, engine, cloud=cloud, samples=samples, jobs=jobs)
    if fix_rounds > 0:  # fixer agents: review, repair, re-check; only the shots that were repaired are rendered again
        key = os.environ.get("GEMINI_API_KEY")
        ask = fixer.gemini_vision(key, os.environ.get("GEMINI_VISION_MODEL", VISION_MODEL)) if key else None

        def redo(_changed, current):
            clips[:] = render_shots(current, work, scale, step, engine, cloud=cloud, samples=samples, jobs=jobs)

        shots, fix_log, issues = fixer.fix_loop(
            shots, work / "frames", {v: v for v in ids.values()}, lambda cur, wanted: replan_shots(ep, lengths, ids, cat, llm, cur, wanted),
            redo, ask, fix_rounds)
        (out_dir / "shots.json").write_text(json.dumps({"shots": shots}, indent=1), encoding="utf-8")
        (out_dir / "review.json").write_text(json.dumps({"rounds": fix_log, "open_issues": issues}, indent=1), encoding="utf-8")
        print(f"fixer: {len(fix_log)} round(s), {len(issues)} open issue(s) (see review.json)", flush=True)
    render_seconds = time.time() - t_render
    ass = add_title_cards(karaoke_ass(spoken, 0.0, total, vertical=True), ep["hook"], min(HOOK_SECONDS, starts[1] if len(starts) > 1 else total), total)
    final = work / "episode.mp4"
    render_window(loud, 0.0, total, [Shot(a, b, c) for a, b, c in zip(starts, ends, clips)], [], ass, final, vertical=True)
    shutil.copyfile(final, out_dir / "episode.mp4")
    return {"title": ep["title"], "seconds": round(total, 1), "shots": len(shots), "plan": report, "voice": narr.info(),
            "render_seconds": round(render_seconds), "scale": scale, "step": step, "engine": engine, "cloud": cloud,
            "wall_seconds": round(time.time() - t0)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m autopilot.story3d")
    ap.add_argument("--profile", default="lighthouse-tales")
    ap.add_argument("--out", type=Path, default=Path("out") / "story3d")
    ap.add_argument("--cache", type=Path, default=Path("cache"))
    ap.add_argument("--premise", default="")
    ap.add_argument("--continue-with", choices=["A", "B"], dest="choice")
    ap.add_argument("--script", type=Path, help="render this script.json instead of calling the writer")
    ap.add_argument("--scale", type=int, default=50, help="render size in percent of 1080x1920 (upscaled after)")
    ap.add_argument("--step", type=int, default=2, help="render every Nth frame: 2 = animation on twos, half the time")
    ap.add_argument("--engine", choices=("eevee", "cycles"), default=None, help="default: eevee here, cycles with --cloud")
    ap.add_argument("--cloud", action="store_true", help="render the shots on Modal (needs `modal setup` once); re-run to resume")
    ap.add_argument("--samples", type=int, default=16, help="quality of each frame")
    ap.add_argument("--fix", action="store_true", help="fixer agents: review the render, repair weak shots, render only those again")
    ap.add_argument("--fix-rounds", type=int, default=2, help="most review-and-repair rounds with --fix")
    ap.add_argument("--jobs", type=int, default=1, help="shots rendered at the same time on this PC (not with --cloud)")
    args = ap.parse_args(argv)
    args.engine = args.engine or ("cycles" if args.cloud else "eevee")
    load_env()
    profile = load_profile(args.profile)
    series = load_series(PROFILES / args.profile)
    key = os.environ.get("GEMINI_API_KEY")
    if args.script:
        ep = json.loads(args.script.read_text(encoding="utf-8"))
    else:
        if not key:
            print("Missing environment variable: GEMINI_API_KEY", file=sys.stderr)
            return 2
        writer = GeminiLLM(key, os.environ.get("GEMINI_WRITER_MODEL", WRITER_MODEL), waits=())
        chosen = (series["episodes"][-1], args.choice) if args.choice else None
        ep = write_episode(writer, profile, series, args.premise, chosen)
        if chosen:
            ep["continues"] = [chosen[0]["number"], chosen[1]]
    planner = GeminiLLM(key, os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")) if key else None
    out_dir = args.out / f"ep{ep.get('number', 1)}-{slug(ep['title'])}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "script.json").write_text(json.dumps(ep, indent=1, ensure_ascii=False), encoding="utf-8")
    meta = make_episode(ep, series, profile, make_voice(profile), out_dir, args.cache, planner, args.scale, args.step, args.engine,
                        args.cloud, args.samples, args.jobs, args.fix_rounds if args.fix else 0)
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(meta))
    print(f"Package: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
