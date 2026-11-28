"""Story mode: animated wooden-figurine episodes (45 to 75 s, vertical) with recurring characters, a hook, a twist and a
two-choice cliffhanger; part 2 follows the audience's choice.

    python -m autopilot.story --profile lighthouse-tales --refs-only          # make the character references once
    python -m autopilot.story --profile lighthouse-tales --premise "..."      # episode 1
    python -m autopilot.story --profile lighthouse-tales --continue-with A    # the next episode, from choice A
    python -m autopilot.story --profile lighthouse-tales --log <folder>/script.json   # add a cloud episode to series.toml

The series bible is profiles/<name>/series.toml (characters, setting, episode log); the voice and picture style are in profile.toml.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import tomllib
from pathlib import Path

import httpx
from PIL import Image, ImageDraw

from autopilot import motion
from autopilot.align import Word
from autopilot.captions import font, karaoke_ass, _time
from autopilot.checks import ffmpeg_exe
from autopilot.llm import GeminiLLM
from autopilot.profile import PROFILES, Profile, load_profile
from autopilot.render import Shot, render_window
from autopilot.story_images import MAX_IMAGE_CALLS, Expect, FluxClient, ShotResult, VisionChecker, make_checked
from autopilot.timeline import Spoken, split_sentences
from autopilot.voice import GeminiVoice, KokoroVoice, VoiceSlot, join_wavs, narrate

WORKERS = 6
WORDS_MIN, WORDS_MAX, HOOK_MAX_WORDS, BEATS_MIN, BEATS_MAX = 110, 180, 12, 8, 14
GAP_SENTENCE, GAP_BEAT, CTA_SECONDS, HOOK_SECONDS = 0.15, 0.3, 2.2, 3.2
SIZE = (1080, 1920)
WRITER_MODEL = "gemini-3-flash-preview"
HANDS = re.compile(r"\b(hand|hands|holding|holds|writing|writes|pen|grab|grabs|grabbing|pointing|points|touch|touches|reaching|reaches|opens|opening|turning|turns the)\b", re.I)
FRAMING = {"wide": "wide shot showing the whole set", "medium": "medium shot, figures seen from head to knees", "close": "close-up shot"}


class StoryError(Exception):
    pass


# ---------- series bible (series.toml) ----------

def _s(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def dump_series(series: dict) -> str:
    """series.toml text. Only the shapes the bible uses: top-level strings, [setting], [[characters]], [[episodes]]."""
    out = [f"name = {_s(series.get('name', ''))}", "", "[setting]"]
    out += [f"{k} = {_s(v)}" for k, v in series.get("setting", {}).items()]
    for c in series.get("characters", []):
        out += ["", "[[characters]]"] + [f"{k} = {_s(v)}" for k, v in c.items()]
    for e in series.get("episodes", []):
        out += ["", "[[episodes]]"]
        for k, v in e.items():
            out.append(f"{k} = {_s(v)}")
    return "\n".join(out) + "\n"


def load_series(folder: Path) -> dict:
    return tomllib.loads((folder / "series.toml").read_text(encoding="utf-8"))


def log_episode(series: dict, ep: dict, chosen_from: tuple[int, str] | None = None) -> dict:
    """Add the episode to the log (a number already logged is replaced); record which choice the previous episode took."""
    eps = [e for e in series.get("episodes", []) if e["number"] != ep["number"]]
    eps.append({
        "number": ep["number"], "title": ep["title"], "summary": ep["summary"],
        "choice_a": ep["cliffhanger"]["choice_a"], "choice_b": ep["cliffhanger"]["choice_b"],
        "outline_a": ep["outlines"]["A"], "outline_b": ep["outlines"]["B"], "chosen": "",
    })
    if chosen_from:
        for e in eps:
            if e["number"] == chosen_from[0]:
                e["chosen"] = chosen_from[1]
    series["episodes"] = sorted(eps, key=lambda e: e["number"])
    return series


# ---------- the writer ----------

SCHEMA = """Answer with JSON only, in exactly this shape:
{"title": "short episode title",
 "summary": "two or three sentences: what happened in this episode, for the series log",
 "hook": "the first narration line, 12 words or fewer",
 "twist_beat": <index (from 0) of the beat holding the twist>,
 "beats": [{"narration": "one or two spoken sentences",
            "shot": {"characters": ["names visibly in the shot, at most 2, [] for an object or scenery shot"],
                     "framing": "wide|medium|close", "action": "what is physically visible, simple and concrete",
                     "setting": "where", "mood": "lighting and feeling"}}],
 "cliffhanger": {"question": "the question put to the audience", "choice_a": "option A, a few words", "choice_b": "option B, a few words"},
 "outlines": {"A": "two sentences: what happens in part 2 if the audience picks A", "B": "same for B"}}"""


def writer_prompt(profile: Profile, series: dict, premise: str = "", chosen: tuple[dict, str] | None = None) -> str:
    chars = "\n".join(f"- {c['name']}: {c['look']}" for c in series["characters"])
    done = "\n".join(f"Episode {e['number']} \"{e['title']}\": {e['summary']} Choices: A) {e['choice_a']} B) {e['choice_b']}."
                     + (f" The audience chose {e['chosen']}." if e.get("chosen") else "") for e in series.get("episodes", []))
    number = len(series.get("episodes", [])) + 1
    parts = [profile.brief(), "## Series bible", f"Setting: {series['setting']['place']}\nRules: {series['setting']['rules']}",
             "Characters (only these may appear):\n" + chars, "## Episodes so far\n" + (done or "None yet. This is episode 1.")]
    if chosen:
        prev, pick = chosen
        parts.append(f"## Write episode {number}\nThe audience chose {pick} after episode {prev['number']}. "
                     f"Write the episode from this outline: {prev['outline_' + pick.lower()]}")
    else:
        parts.append(f"## Write episode {number}\n" + (f"Premise: {premise}\n" if premise else "Invent a fresh story; do not repeat an earlier plot.\n"))
    parts.append(f"Total narration 120 to 150 words over {BEATS_MIN + 2} to {BEATS_MAX - 2} beats. The first sentence is {HOOK_MAX_WORDS} words or fewer. "
                 "The last beat asks the question and ends with the words \"Comment A or B.\" Never put text, signs or writing in a shot's action.\n" + SCHEMA)
    return "\n\n".join(parts)


def validate(ep: dict, names: list[str]) -> list[str]:
    """Free checks on a written episode: an empty list means it passes."""
    p = []
    beats = ep.get("beats") or []
    if not BEATS_MIN <= len(beats) <= BEATS_MAX:
        p.append(f"{len(beats)} beats; need {BEATS_MIN} to {BEATS_MAX}")
    texts = [str(b.get("narration", "")).strip() for b in beats]
    if not all(texts):
        p.append("a beat has no narration")
    words = sum(len(t.split()) for t in texts)
    if not WORDS_MIN <= words <= WORDS_MAX:
        p.append(f"{words} words of narration; need {WORDS_MIN} to {WORDS_MAX}")
    if texts and texts[0]:
        first = (split_sentences(texts[0]) or [texts[0]])[0]
        if len(first.split()) > HOOK_MAX_WORDS:
            p.append(f"first line has {len(first.split())} words; need {HOOK_MAX_WORDS} or fewer")
    for i, b in enumerate(beats):
        shot = b.get("shot") or {}
        chars = shot.get("characters") or []
        if len(chars) > 2 or any(c not in names for c in chars):
            p.append(f"beat {i}: characters must be from {names}, at most 2 (got {chars})")
        if shot.get("framing") not in FRAMING:
            p.append(f"beat {i}: framing must be wide, medium or close")
    tb = ep.get("twist_beat")
    if not isinstance(tb, int) or not 1 <= tb < max(len(beats), 1):
        p.append("twist_beat must be the index of a beat after the first")
    c = ep.get("cliffhanger") or {}
    a, b = str(c.get("choice_a", "")).strip(), str(c.get("choice_b", "")).strip()
    if not a or not b or a.lower() == b.lower():
        p.append("the cliffhanger needs two different choices A and B")
    if texts and "comment" not in texts[-1].lower():
        p.append("the last beat must ask the audience to comment A or B")
    out = ep.get("outlines") or {}
    if not (str(out.get("A", "")).strip() and str(out.get("B", "")).strip()):
        p.append("outlines A and B are both needed")
    for k in ("title", "summary"):
        if not str(ep.get(k, "")).strip():
            p.append(f"missing {k}")
    return p


def write_episode(llm, profile: Profile, series: dict, premise: str = "", chosen: tuple[dict, str] | None = None, tries: int = 3) -> dict:
    """One Gemini call (JSON); a failed free check sends the problems back for another go, up to `tries` calls."""
    prompt = writer_prompt(profile, series, premise, chosen)
    names = [c["name"] for c in series["characters"]]
    problems: list[str] = []
    for _ in range(tries):
        ask = prompt if not problems else prompt + "\n\nYour last answer failed these checks, fix them:\n- " + "\n- ".join(problems)
        try:
            ep = json.loads(llm.complete(ask))
            if isinstance(ep, list):
                ep = ep[0]
            problems = validate(ep, names)
        except (ValueError, TypeError, AttributeError) as e:
            ep, problems = {}, [f"answer was not valid JSON for the schema ({type(e).__name__})"]
        if not problems:
            ep["number"] = len(series.get("episodes", [])) + 1
            ep["hook"] = (split_sentences(ep["beats"][0]["narration"]) or [ep["beats"][0]["narration"]])[0]
            return ep
    raise StoryError("the writer's episode failed the checks: " + "; ".join(problems))


# ---------- shot prompts ----------

def shot_prompt(style: str, shot: dict, chars: dict[str, dict]) -> tuple[str, list[str], Expect]:
    """(prompt, character names in reference-image order, what the vision check should find)."""
    names = [n for n in shot.get("characters", []) if n in chars][:2]
    bits = [style, FRAMING.get(shot.get("framing"), FRAMING["medium"]) + ".", f"Setting: {shot.get('setting', '')}.", f"{shot.get('action', '')}.",
            f"Mood: {shot.get('mood', '')}."]
    if names:
        bits.append(" ".join(f"{'The figure' if len(names) == 1 else 'Figure ' + str(i + 1)} is {n} from reference image {i + 1}, keep exactly the same face, body and outfit: {chars[n]['outfit']}." for i, n in enumerate(names)))
        bits.append("Exactly one full-size figure, human-sized, standing on the floor." if len(names) == 1 else
                    "Exactly two figures and no others, both figures human-sized, standing on the floor.")
        if HANDS.search(shot.get("action", "")):
            bits.append("Carved wooden hands with visible joints, never human hands.")
    else:
        bits.append("An empty scene with no figures and no people, no hands.")
    bits.append("No text, no letters, no writing in the image.")
    expect = Expect(len(names), [f"{n}: {chars[n]['outfit']}" for n in names])
    return " ".join(b for b in bits if b.strip()), names, expect


def ref_prompt(style: str, char: dict) -> str:
    return (f"{style}. {char['look']}. One single full-body figure standing straight, front three-quarter view, plain neutral grey studio background, "
            "even soft light, human-sized proportions, carved wooden hands. No text.")


def ensure_refs(series: dict, folder: Path, gen, checker, style: str, fallback_dir: Path) -> tuple[dict[str, Path], dict]:
    """Reference picture per character: the saved one, or made now (checked, saved in the profile, reused forever)."""
    refs, meta = {}, {}

    def one(c):
        path = folder / c["ref"]
        if path.exists():
            return c["name"], path, None
        res = make_checked(gen, checker, ref_prompt(style, c), [], Expect(1, [f"{c['name']}: {c['outfit']}"]), 11)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(res.path, path)
        except OSError:  # a read-only profile folder (cloud): keep it beside the episode instead
            path = fallback_dir / "refs" / Path(c["ref"]).name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(res.path, path)
        return c["name"], path, res.meta()

    with ThreadPoolExecutor(WORKERS) as pool:  # the references are made at the same time
        for name, path, m in pool.map(one, series["characters"]):
            refs[name] = path
            if m:
                meta[name] = m
    return refs, meta


# ---------- render ----------

def timeline(narr, beats: list[dict]) -> tuple[list[Spoken], list[float], list[Path], list[float], float]:
    """Sentences on one timeline: (spoken, start of each beat, wav pieces, gap after each piece, end of the last word)."""
    spoken, starts, paths, gaps, t = [], [], [], [], 0.0
    for n in range(len(beats)):
        starts.append(t)
        for j, line in enumerate(split_sentences(beats[n]["narration"])):
            length = narr.lengths[n][j]
            spoken.append(Spoken(n, line, t, t + length, [Word(w.text, t + w.start, t + w.end) for w in narr.words[n][j]]))
            gap = GAP_BEAT if j == len(narr.lengths[n]) - 1 else GAP_SENTENCE
            paths.append(narr.paths[n][j])
            gaps.append(gap)
            t += length + gap
    return spoken, starts, paths, gaps, spoken[-1].end


def make_voice(profile: Profile, env=os.environ) -> VoiceSlot:
    key = env.get("GEMINI_API_KEY")
    gemini = [GeminiVoice(key, e, profile.gemini_voice, profile.style_tags) for e in profile.engines if e != "kokoro"] if key else []
    kokoro = (lambda: KokoroVoice(profile.kokoro_voice, profile.speed)) if "kokoro" in profile.engines else None
    return VoiceSlot(gemini, kokoro)


def normalise(src: Path, dst: Path) -> None:
    r = subprocess.run([ffmpeg_exe(), "-y", "-nostdin", "-loglevel", "error", "-i", str(src), "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000", str(dst)],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("loudness normalisation failed: " + r.stderr[-300:])


def add_title_cards(ass: str, hook: str, hook_end: float, total: float) -> str:
    """The karaoke ASS plus the big hook line over the first shot and "A or B? Comment below" over the last CTA_SECONDS."""
    name = font(hook)[0]
    style = lambda n, size, align, mv: (f"Style: {n},{name},{size},&H00FFFFFF&,&H00FFFFFF&,&H00000000&,&H00000000&,-1,0,0,0,100,100,0,0,1,10,3,{align},70,70,{mv},1")
    lines = ass.splitlines()
    at = next(i for i, l in enumerate(lines) if l.startswith("Style: Karaoke")) + 1
    lines[at:at] = [style("Hook", 104, 8, 300), style("Cta", 120, 5, 0)]
    text = hook.replace("\\", "").replace("{", "(").replace("}", ")")
    fade, pos, col, small = "{\\fad(0,250)}", "{\\pos(540,700)\\fad(200,0)\\c&H00FFFF&}", "{\\fs80\\c&HFFFFFF&}", "\\N"
    lines.append(f"Dialogue: 1,{_time(0)},{_time(hook_end)},Hook,,0,0,0,,{fade}{text}")
    lines.append(f"Dialogue: 1,{_time(total - CTA_SECONDS)},{_time(total)},Cta,,0,0,0,,{pos}A or B?{small}{col}Comment below")
    return "\n".join(lines) + "\n"


def contact_sheet(results: list[ShotResult], out: Path, cols: int = 6) -> None:
    w, h = 216, 384
    rows = (len(results) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w, rows * h), "black")
    d = ImageDraw.Draw(sheet)
    for i, r in enumerate(results):
        im = Image.open(r.path).convert("RGB").resize((w - 6, h - 6))
        x, y = i % cols * w, i // cols * h
        sheet.paste(im, (x + 3, y + 3))
        d.rectangle([x, y, x + w - 1, y + h - 1], outline="lime" if r.passed else "red", width=3)
        fails = ",".join(r.attempts[-1]["failures"] if r.kept == "second" else r.attempts[0]["failures"])
        d.rectangle([x + 3, y + 3, x + w - 4, y + 34], fill="black")
        d.text((x + 8, y + 8), f"{i + 1} {'ok' if r.passed else 'FAIL'} {fails}"[:34], fill="white")
    sheet.save(out, quality=88)


def render_episode(ep: dict, series: dict, profile: Profile, gen, checker, voice, out_dir: Path, cache: Path, folder: Path) -> dict:
    t0 = time.time()
    work = out_dir / "work"
    work.mkdir(parents=True, exist_ok=True)
    chars = {c["name"]: c for c in series["characters"]}
    refs, ref_meta = ensure_refs(series, folder, gen, checker, profile.ai_style, out_dir)
    def shot(i: int) -> ShotResult:  # generate, check and (if needed) re-roll one shot: shots run side by side
        prompt, names, expect = shot_prompt(profile.ai_style, ep["beats"][i]["shot"], chars)
        seed = int(hashlib.sha1(f"{ep['title']}|{i}".encode()).hexdigest()[:6], 16)
        res = make_checked(gen, checker, prompt, [refs[n] for n in names], expect, seed)
        print(f"shot {i + 1}/{len(ep['beats'])}: {'ok' if res.passed else 'FAIL ' + str(res.attempts[-1]['failures'])}", flush=True)
        return res

    with ThreadPoolExecutor(WORKERS) as pool:
        results: list[ShotResult] = list(pool.map(shot, range(len(ep["beats"]))))
    texts = [split_sentences(b["narration"]) for b in ep["beats"]]
    narr = narrate(voice, texts, work, cache / "voice")
    spoken, starts, paths, gaps, speech_end = timeline(narr, ep["beats"])
    total = speech_end + CTA_SECONDS
    raw, loud = work / "narration_raw.wav", work / "narration.wav"
    join_wavs(paths, gaps, raw)
    normalise(raw, loud)
    shots, last_move = [], None
    for i, (beat, res) in enumerate(zip(ep["beats"], results)):
        a, b = starts[i], (starts[i + 1] if i + 1 < len(starts) else total)
        move = motion.choose_move(last_move, f"{ep['title']}{i}", emphasis=i == ep["twist_beat"])
        clip = work / f"shot{i + 1:02d}.mp4"
        layered = bool(beat["shot"].get("characters"))
        try:
            motion.parallax_clip(res.path, b - a, SIZE, move, clip, layered=layered)
            shots.append(Shot(a, b, clip))
            last_move = move
        except Exception as e:  # no depth model: the renderer's plain zoom on the still
            print(f"motion failed on shot {i + 1} ({type(e).__name__}); plain zoom")
            shots.append(Shot(a, b, res.path))
    overlays = [Overlay(0.0, min(HOOK_SECONDS, starts[1]), ep["hook"], "title"), Overlay(total - CTA_SECONDS, total, "A or B?\nComment below", "card")]
    final = work / "episode.mp4"
    render_window(loud, 0.0, total, shots, [], ass, final, vertical=True)
    shutil.copyfile(final, out_dir / "episode.mp4")
    contact_sheet(results, out_dir / "contact.jpg")
    ok = sum(r.passed for r in results)
    meta = {
        "title": ep["title"], "seconds": round(total, 1), "words": sum(len(t.split()) for b in ep["beats"] for t in [b["narration"]]),
        "voice": narr.info(), "image_calls": gen.calls, "image_cache_hits": gen.hits, "vision_calls": checker.calls,
        "checks": {"passed": ok, "failed": len(results) - ok, "rerolls": sum(r.rerolled for r in results)},
        "shots": [r.meta() for r in results], "references": ref_meta, "wall_seconds": round(time.time() - t0),
    }
    return meta


# ---------- command line ----------

def load_env(path: Path = Path(".env")) -> None:
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "episode"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m autopilot.story")
    ap.add_argument("--profile", default="lighthouse-tales")
    ap.add_argument("--out", type=Path, default=Path("out") / "story")
    ap.add_argument("--cache", type=Path, default=Path("cache"))
    ap.add_argument("--premise", default="")
    ap.add_argument("--continue-with", choices=["A", "B"], dest="choice")
    ap.add_argument("--refs-only", action="store_true", help="make the character reference pictures and stop")
    ap.add_argument("--script", type=Path, help="render this script.json instead of calling the writer")
    ap.add_argument("--log", type=Path, help="add this script.json's episode to series.toml and stop")
    ap.add_argument("--update-bible", action="store_true", help="after a run, add the episode to series.toml")
    ap.add_argument("--max-images", type=int, default=MAX_IMAGE_CALLS)
    args = ap.parse_args(argv)
    load_env()
    profile = load_profile(args.profile)
    folder = PROFILES / args.profile
    series = load_series(folder)
    chosen = None
    if args.log:
        ep = json.loads(args.log.read_text(encoding="utf-8"))
        prev = ep.get("continues")
        log_episode(series, ep, tuple(prev) if prev else None)
        (folder / "series.toml").write_text(dump_series(series), encoding="utf-8")
        print(f"Logged episode {ep['number']} in {folder / 'series.toml'}")
        return 0
    for key in ("GEMINI_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_AI_TOKEN"):
        if not os.environ.get(key):
            print(f"Missing environment variable: {key}", file=sys.stderr)
            return 2
    client = httpx.Client(timeout=180)
    gen = FluxClient(os.environ["CLOUDFLARE_ACCOUNT_ID"], os.environ["CLOUDFLARE_AI_TOKEN"], args.cache / "story", args.max_images, client)
    checker = VisionChecker(os.environ["GEMINI_API_KEY"], client=client)
    if args.refs_only:
        refs, meta = ensure_refs(series, folder, gen, checker, profile.ai_style, args.out)
        print(json.dumps({"refs": {k: str(v) for k, v in refs.items()}, "meta": meta, "image_calls": gen.calls}, indent=1))
        return 0
    if args.script:
        ep = json.loads(args.script.read_text(encoding="utf-8"))
    else:
        if args.choice:
            prev = series["episodes"][-1]
            chosen = (prev, args.choice)
        llm = GeminiLLM(os.environ["GEMINI_API_KEY"], os.environ.get("GEMINI_WRITER_MODEL", WRITER_MODEL), waits=())
        ep = write_episode(llm, profile, series, args.premise, chosen)
        if chosen:
            ep["continues"] = [chosen[0]["number"], chosen[1]]
    out_dir = args.out / f"ep{ep['number']}-{slug(ep['title'])}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "script.json").write_text(json.dumps(ep, indent=1, ensure_ascii=False), encoding="utf-8")
    meta = render_episode(ep, series, profile, gen, checker, make_voice(profile), out_dir, args.cache, folder)
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.update_bible:
        log_episode(series, ep, tuple(ep["continues"]) if ep.get("continues") else None)
        (folder / "series.toml").write_text(dump_series(series), encoding="utf-8")
    print(json.dumps({k: meta[k] for k in ("seconds", "words", "voice", "image_calls", "checks", "wall_seconds")}))
    print(f"Package: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
