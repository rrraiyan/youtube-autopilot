import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import httpx

from autopilot.footage import pexels_candidates, pick_clip, pixabay_candidates
from autopilot import aiimage, archives, calllog, captions, choices, library, music, nasa, relevance, trace
from autopilot.images import STILL_SECONDS, _words, pick_image
from autopilot.images import search as search_images
from autopilot.maps import map_clip
from autopilot.models import Clip
from autopilot.decisions import DECISION_MODEL, GeminiDecision
from autopilot.judge import PictureJudge
from autopilot.providers import OPENROUTER_VISION_BACKUP, build_models, check_models, openrouter_vision
from autopilot.llm import DEFAULT_CHEAP, Fallback, GeminiLLM, TryEach, _leaf, _names, tiny_jpeg
from autopilot.package import slugify
from autopilot import pipeline
from autopilot.pipeline import _direct_sections, _write_reels, load_avoid, load_package, make_video, music_track, render_package, save_directed
from autopilot.profile import Profile, load_profile
from autopilot.voice import GeminiVoice, KokoroVoice, VoiceSlot

MIN_EXAMPLES = 2  # fewer example scripts in the profile folder: the team's R2 library is read too
MUSIC = Path(__file__).resolve().parents[2] / "music"  # the owner's tracks, one folder per niche; AUTOPILOT_MUSIC names another folder (the cloud's)


def load_settings(profile: str | None) -> dict:
    """The profile's voice and speed (profiles/<name>/profile.toml) over today's defaults."""
    p = load_profile(profile)
    return {"voice": p.kokoro_voice, "speed": p.speed}


def choose_finder(env, cache_dir: Path, client: httpx.Client):
    """find(query, section_words, used_clip_names) -> a new matching clip, or None."""
    if env.get("PIXABAY_API_KEY"):
        def search(query, tall=None):
            return pixabay_candidates(query, cache_dir, env["PIXABAY_API_KEY"], client)
    elif env.get("PEXELS_API_KEY"):
        def search(query, tall=None):
            return pexels_candidates(query, cache_dir, env["PEXELS_API_KEY"], client, *([] if tall is None else [tall]))
    else:
        print("No stock video key set: sections will use plain title cards.")
        return lambda query, words=frozenset(), used=frozenset(): None
    archive = archives.archive_video_finder(cache_dir, client)  # public-domain and CC video, for the shots stock sites have nothing for

    def find(query, words=frozenset(), used=frozenset(), tall=None, avoid=(), fits=None):
        return (pick_clip(search(query, tall), set(words), set(used), cache_dir, client, min_overlap=1, describe=query, tall=tall,
                          avoid=tuple(avoid), fits=fits)
                or archive(query, words, used, tall, **({"avoid": avoid} if avoid else {}), **({"fits": fits} if fits else {})))

    return find


def make_voice(profile: Profile, env=None) -> VoiceSlot:
    """The profile's voice order: its Gemini models (when there is a key), then Kokoro, which is only built if it is needed."""
    env = os.environ if env is None else env
    key = env.get("GEMINI_API_KEY")
    first = choices.picked("explainer.voice").partition(":")[2]
    engines = [e for e in dict.fromkeys([first, *profile.engines]) if e and e != "kokoro"]
    gemini = [GeminiVoice(key, e, profile.gemini_voice, profile.style_tags) for e in engines] if key else []
    kokoro = (lambda: KokoroVoice(profile.kokoro_voice, profile.speed)) if "kokoro" in profile.engines else None
    return VoiceSlot(gemini, kokoro)


def image_finder(cache_dir: Path, client: httpx.Client, profile: Profile | None = None, env=None):
    """find(query, words, used_names) -> a real photo, or None.

    The profile's extra_image_sources (e.g. "nasa") are tried first, then Wikimedia Commons, Openverse, Pixabay
    photos and Pexels photos (these two only with their key) and The Met; the first source with a fitting photo wins.
    """
    env = env or {}
    extra = {"nasa": nasa.search}
    sources = [extra[s] for s in (profile.extra_image_sources if profile else []) if s in extra] + [search_images]
    sources.append(archives.openverse_search)
    if env.get("PIXABAY_API_KEY"):
        sources.append(lambda q, cache, client: archives.pixabay_photo_search(q, cache, env["PIXABAY_API_KEY"], client))
    if env.get("PEXELS_API_KEY"):
        sources.append(lambda q, cache, client: archives.pexels_photo_search(q, cache, env["PEXELS_API_KEY"], client))
    sources.append(archives.met_search)
    names = [s for s in (profile.extra_image_sources if profile else []) if s in extra] + ["commons", "openverse"]
    names += [n for n, key in (("pixabay", "PIXABAY_API_KEY"), ("pexels", "PEXELS_API_KEY")) if env.get(key)] + ["met"]

    def find(query, words=frozenset(), used=frozenset(), tall=None, avoid=(), fits=None, by_name=""):
        """`fits(words of a photo)` says which photos may be used at all. `by_name` (the proper name in the description) is searched
        when no source has a fitting photo for the whole description; the photo must still fit, and pass the picture check for,
        the whole description."""
        for asked in (query, by_name) if by_name and by_name.lower() != query.lower() else (query,):
            for search in sources:
                clip = pick_image(search(asked, cache_dir, client), set(words), set(used), cache_dir, client, describe=query, tall=tall,
                                  avoid=tuple(avoid), fits=fits)
                if clip is not None:
                    return clip
        return None

    find.sources = tuple(names)  # the bank's cache key includes them
    return find


def map_finder(cache_dir: Path, client: httpx.Client):
    """find("Egypt") -> a map of the country, or None. A country's map may be used again, so used names are ignored."""
    return lambda query, words=frozenset(), used=frozenset(): map_clip(query, cache_dir, client)


OPENROUTER_JUDGE_CALLS = 30  # judge calls on the OpenRouter backup, inside its 50 free calls a day
MAX_AI_IMAGES = 30  # new pictures per run for the long video when the profile sets no limit, to stay inside the free daily allowance


AI_PAUSE = 60.0  # seconds the AI picture finder rests after two failures in a row, then tries again


def ai_finder(env, cache_dir: Path, client: httpx.Client, limit: int | None = None, style: str | None = None,
              pause: float = AI_PAUSE, clock=time.monotonic):
    """find(description) -> an AI illustration, or None. None itself (with a note) unless both Cloudflare variables are set.

    At most `limit` new pictures per finder (the profile's max_ai_images; default MAX_AI_IMAGES). Two failures in a row mean
    Cloudflare is down: the finder rests for `pause` seconds, then asks again (it never gives up for the whole run).
    """
    limit = MAX_AI_IMAGES if limit is None else limit
    account, token = env.get("CLOUDFLARE_ACCOUNT_ID"), env.get("CLOUDFLARE_AI_TOKEN")
    if not (account and token):
        print("No Cloudflare keys set: no AI illustrations.")
        calllog.degrade("ai_pictures", "no Cloudflare keys set: no AI illustrations")
        return None
    made = []
    failures = []  # a run of failures in a row means Cloudflare is down: rest, then try again
    state = {"down_since": None, "capped": False, "outage": False}

    def find(query, words=frozenset(), used=frozenset()):
        fresh = not aiimage.path_for(query, cache_dir, style).exists()
        if fresh and len(made) >= limit:
            if not state["capped"]:
                state["capped"] = True
                calllog.degrade("ai_pictures", f"the limit of {limit} new AI pictures was reached; later shots use other sources")
            return None
        if len(failures) >= 2:
            if clock() - state["down_since"] < pause:
                return None
            failures.clear()  # the pause is over: try again
        path = aiimage.generate(query, cache_dir, client, account, token, style)
        if path is None and aiimage.USED_UP.is_set():
            return None  # out for the day (said once by aiimage), not an outage to wait out
        if path is None:
            failures.append(query)
            if len(failures) >= 2:
                state["down_since"] = clock()
                if not state["outage"]:  # one line per outage, not one per pause
                    state["outage"] = True
                    calllog.degrade("ai_pictures", f"AI pictures failed twice in a row; resting {pause:g} s between tries until they work again")
            return None
        failures.clear()
        state["outage"] = False
        if fresh:
            made.append(path)
        return Clip(path, aiimage.CREDIT_URL, aiimage.CREDIT, STILL_SECONDS, frozenset(_words(query)))

    return find


def _music(profile: str | None, slug: str, mood: str = "", cache_dir: Path = Path("cache")) -> Path | None:
    """The track for this video: the owner's music/<profile>/ folder, their Drive folder, then free-licence music from the web
    (autopilot.music). None when none is found (the video then has no music)."""
    folder = Path(os.environ["AUTOPILOT_MUSIC"]) if os.environ.get("AUTOPILOT_MUSIC") else MUSIC
    try:
        track = music.find_track(profile, mood, slug, cache_dir, local_root=folder)
    except Exception as e:  # music is never worth failing a run over
        calllog.degrade("music", f"music lookup failed ({type(e).__name__})")
        return None
    return track.path if track else None


# 23 Dec: gemini-3.7-flash is only another name for gemini-3.8-flash and gemini-3.5-flash for gemini-3.6-flash, so neither is spare capacity
DEFAULT_WRITERS = "gemini-helium,gemini-4-hydrogen,gemini-3.8-flash,gemini-3.6-flash,gemini-3-flash-preview"


JUDGE_RETRY_WAIT = 20.0  # seconds before the picture check is tried once more when no model answered it


class RunStopped(RuntimeError):
    """The run must not go on: main() turns it into a failed run (issues.json and run_log.txt written)."""


def _make_judge(key: str, cheap_names: list[str], env=os.environ, retry_wait: float = JUDGE_RETRY_WAIT, sleep=time.sleep) -> PictureJudge | None:
    """A picture judge on every vision model that answers a tiny picture, in order: the Gemini cheap models, then Google's decision
    model (its own, far larger free allowance), then the OpenRouter ones (Nemotron VL, Gemma 4 31B; 50 free calls a day between
    them). Each judge call goes to the first; when it fails, the same call goes to the next (17 Dec: a 503 used to leave a batch
    unjudged). When no model answers, the check is made once more after `retry_wait` seconds; None when it still fails (the caller
    stops the run: picture quality is not optional). A model that did not answer the check, while another did, goes to the end of the
    line instead of out: in all five test runs of December both OpenRouter models were only busy at the start, were dropped, and were
    missing when the Gemini allowance ran out."""
    models = [GeminiLLM(key, m, role="judge", timeout=60) for m in cheap_names]
    decision = env.get("GEMINI_DECISION_MODEL", DECISION_MODEL)  # set it empty to judge without the decision model
    models += [GeminiDecision(key, decision)] if decision else []
    models += [m for m in (openrouter_vision(env), openrouter_vision(env, model=OPENROUTER_VISION_BACKUP)) if m is not None]
    first = choices.picked("explainer.pictures")
    models.sort(key=lambda m: trace.name_of(m) != first)  # the one chosen on the dashboard leads; the rest keep their order
    alive = []
    for attempt in (1, 2):
        alive = [m for m, ok in zip(models, check_models(models, jpeg=tiny_jpeg())) if ok]
        if alive:
            break
        if attempt == 1:
            print(f"No model answered a picture check; trying again in {retry_wait:g} s")
            sleep(retry_wait)
    if not alive:
        print("No model answered a picture check, twice")
        return None
    if first and trace.name_of(alive[0]) != first:
        trace.switch("judge", first, trace.name_of(alive[0]), "it didn't answer when it was checked")
    only_openrouter = all(getattr(m, "provider", None) is not None and getattr(m.provider, "name", "") == "openrouter" for m in alive)
    later = [m for m in models if m not in alive]
    print(f"Picture judge: {' then '.join(m.model for m in alive)}" + (f"; last, if they answer later: {', '.join(m.model for m in later)}" if later else ""))
    return PictureJudge(TryEach(alive + later), **({"max_calls": OPENROUTER_JUDGE_CALLS} if only_openrouter else {}))


@dataclass
class Kit:
    """What a run needs besides its folders: the model chains, the picture judge and the voice."""
    llm: object
    writer: object
    judge: PictureJudge
    voice: VoiceSlot


def _lead(job: str, role: str, usual, env):
    """The AI chosen on the dashboard in front of the usual ones, which take over call by call when it fails."""
    ai = choices.picked(job)
    if not ai:
        return usual
    try:
        return Fallback(choices.text_ai(ai, role, env), usual)
    except choices.NotConnected as e:
        trace.switch(role, ai, trace.name_of(_leaf(usual)), "it isn't connected", str(e))
        return usual


def build_kit(profile: Profile, env=None) -> Kit:
    """The setup both a new run and a re-render use: the picture-check model, the model chains (each model asked one tiny question),
    the picture judge and the voice. Raises RunStopped when the run could not produce good pictures."""
    env = os.environ if env is None else env
    key = env["GEMINI_API_KEY"]
    seen = relevance.status()  # loads the picture-check model now; without it every picture would pass unchecked
    if not seen["available"]:
        raise RunStopped(f"the picture-relevance model (CLIP) is not available ({seen.get('reason', 'unknown reason')}): "
                         "without it no picture is checked against its description")
    calllog.step("Checking which AI models answer")
    # Which Gemini models, best first: the first of each list that answers the preflight below writes (or checks); the later ones
    # back it up. GEMINI_WRITER_MODEL / GEMINI_WRITER_BACKUP / GEMINI_MODEL, when set and the new lists are not, still work.
    writer_names = _names(env, "GEMINI_WRITER_MODELS", DEFAULT_WRITERS, "GEMINI_WRITER_MODEL", "GEMINI_WRITER_BACKUP")
    cheap_names = _names(env, "GEMINI_CHEAP_MODELS", DEFAULT_CHEAP, "GEMINI_MODEL")
    # waits=(10,) for the writer: a 503 ("high demand", often gone in seconds) or a per-minute 429 gets one more try, then the next
    # model takes over. Timeouts: the writer thinks before it answers and is slow when Gemini is busy (16 Dec: 66 s for a tiny
    # question), so 300 s; checks and the picture judge get 60 s; a timeout is not retried on the same model.
    gemini_writer = [GeminiLLM(key, m, role="writer", timeout=300, waits=(10,)) for m in writer_names]
    gemini_cheap = [GeminiLLM(key, m, role="checks", timeout=60) for m in cheap_names]
    # other providers from .env (Nemotron on NVIDIA, Groq, OpenRouter, any OpenAI-style API): see providers.py.
    # The preflight sends each model one tiny call at the start (about 8 calls in all, plus 1-2 with a picture for the judge).
    llm, writer, extra = build_models(env, gemini_cheap, gemini_writer, preflight=True)
    if extra:
        print(f"Other AI providers: {', '.join(extra)}")
    writer, llm = _lead("explainer.write", "writer", writer, env), _lead("explainer.check", "checks", llm, env)
    judge = _make_judge(key, cheap_names, env)
    if judge is None:
        raise RunStopped("no model could check pictures (the picture judge): the run stops rather than keep pictures unchecked")
    return Kit(llm, writer, judge, make_voice(profile))


def _fail(out_root: Path, topic: str, e: Exception) -> int:
    """A failed run: the reason printed, issues.json, model_calls.json and run_log.txt written in the package folder."""
    detail = f"{type(e).__name__}: {e}"
    print(calllog.LOG.table())
    print(f"Run failed: {detail}", file=sys.stderr)
    folder = out_root / slugify(topic)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "issues.json").write_text(json.dumps([{"check": "run", "detail": detail}], indent=2), encoding="utf-8")
    calllog.LOG.write(folder)
    calllog.save_run_log(folder)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot", description="Turn a topic into a YouTube video package.")
    parser.add_argument("topic")
    parser.add_argument("--url", action="append", default=[], help="a source page to use; repeat for more")
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--cache", type=Path, default=Path("cache"))
    parser.add_argument("--profile", help="profile folder under profiles/ to follow, e.g. geography (default: playbook.md)")
    parser.add_argument(
        "--from-package", type=Path, metavar="FOLDER",
        help="re-render a saved package's script (no research; the models still check and re-pick pictures); the topic names the new folder",
    )
    parser.add_argument("--notes", type=Path, metavar="FILE", help="learned rules to append to the playbook")
    args = parser.parse_args(argv)

    profile = load_profile(args.profile)
    if len(profile.examples) < MIN_EXAMPLES:  # the team's R2 library adds example scripts when it is set up (autopilot.library)
        try:
            profile.examples += library.example_scripts(args.profile or "default", args.cache, limit=MIN_EXAMPLES - len(profile.examples) + 1)
        except Exception as e:
            calllog.degrade("examples", f"example scripts lookup failed ({type(e).__name__})")
    playbook_text = profile.brief()
    pipeline.configure_channel(profile.bank_padding, profile.picture_rules)
    captions.set_look(profile.caption_look)
    if args.notes:
        if not args.notes.is_file():
            print(f"Notes file not found: {args.notes}", file=sys.stderr)
            return 2
        playbook_text += "\n\n## Learned from the owner's decisions\n" + args.notes.read_text(encoding="utf-8")
    if not os.environ.get("GEMINI_API_KEY"):
        print("Missing environment variable: GEMINI_API_KEY", file=sys.stderr)
        return 2
    if args.from_package:
        return _rerender(args, profile, playbook_text)

    started = time.monotonic()
    calllog.LOG.clear()
    calllog.capture()  # every printed line also goes to run_log.txt in the package
    try:
        kit = build_kit(profile)
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            out_dir, issues = make_video(
                args.topic, args.url, args.out, args.cache, playbook_text, kit.llm, kit.voice,
                choose_finder(os.environ, args.cache, client), client, image_finder(args.cache, client, profile, os.environ),
                writer=kit.writer, find_map=map_finder(args.cache, client),
                find_ai=ai_finder(os.environ, args.cache, client, profile.max_ai_images, profile.ai_style or None),
                music=_music(args.profile, slugify(args.topic), profile.music_mood, args.cache),
                reels=True, find_ai_reels=ai_finder(os.environ, args.cache, client, profile.max_ai_reel_images, profile.ai_style or None),
                long_pacing=profile.long_pacing, reel_pacing=profile.reel_pacing, concept=profile.concept,
                reel_count=profile.reel_count, text_overlays=profile.text_overlays,
                judge=kit.judge, director=True,  # the cheap model only: better descriptions, then a look at the chosen pictures
            )
    except Exception as e:
        return _fail(args.out, args.topic, e)
    return _finish(out_dir, issues, kit, started)


def _finish(out_dir: Path, issues: list, kit: Kit, started: float) -> int:
    """The end of a run: what was made, what went wrong or weaker than planned, and the run log saved in the package."""
    print(f"Package: {out_dir}")
    print(f"AI calls: {kit.llm.calls + (kit.writer.calls if kit.writer is not kit.llm else 0)}")
    print(calllog.LOG.table())
    print(f"Minutes: {(time.monotonic() - started) / 60:.1f}")
    _print_fallbacks(out_dir)
    calllog.LOG.report_source_errors()
    qa = _print_qa(out_dir)
    _save_late_notes(out_dir, qa)
    _print_degraded()
    for issue in issues:
        print(f"Issue ({issue.check}): {issue.detail}")
    calllog.save_run_log(out_dir)
    return 1 if issues else 0


def _print_degraded() -> None:
    found = calllog.LOG.degraded()
    if not found:
        print("Degraded: none")
        return
    print(f"Degraded: {len(found)} place(s) where the run went on in a weaker way")
    for d in found:
        print(f"  {d['kind']}: {d['detail']}")


def _save_late_notes(out_dir: Path, qa: list | None) -> None:
    """metadata.json again with what happened after the package was written: the full degraded list and the QA notes."""
    path = out_dir / "metadata.json"
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    meta["degraded"] = calllog.LOG.degraded()
    if qa is not None:
        meta["qa"] = [{"check": i.check, "detail": i.detail} for i in qa]
    path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def _print_fallbacks(out_dir: Path) -> None:
    try:
        meta = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    counts = meta.get("picture_fallbacks")
    if counts:
        print(f"Pictures: {counts['reused']} reused, {counts['any_earlier']} any earlier, {counts['card']} cards")
    seen = meta.get("relevance")
    if seen:
        print(f"Relevance: {seen['scored']} candidates scored, {seen['rejected']} rejected")


def _print_qa(out_dir: Path) -> list | None:
    """Run the quality checks on the finished package, print what they find and return the notes (None when they did not run).
    Never fails or blocks the run, and never changes the exit code or issues.json (the engine reads those): the notes go into
    metadata.json under "qa"; `python -m autopilot.qa <folder>` writes the list into issues.json."""
    if not (out_dir / "video.mp4").is_file():
        return None  # the script stopped at its checks: nothing was rendered
    try:
        from autopilot import qa
        found = qa.check_package(out_dir)
    except Exception as e:
        print(f"QA checks skipped: {type(e).__name__}: {e}")
        calllog.degrade("qa", f"the quality checks could not run ({type(e).__name__}: {str(e)[:150]})")
        return None
    print(f"QA: {len(found)} note(s)")
    for issue in found:
        print(f"QA ({issue.check}): {issue.detail}")
    return found


def _rerender(args, profile: Profile, playbook_text: str) -> int:
    """--from-package: the same setup as a new run (model chains, picture judge, voice), the director for sections with no picture
    descriptions, the reels when the package has none, and the same failure handling."""
    started = time.monotonic()
    calllog.LOG.clear()
    calllog.capture()
    out_dir = args.out / slugify(args.topic)
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        script, sources = load_package(args.from_package)
        avoid = load_avoid(args.from_package)
        kit = build_kit(profile)
        future = None
        if any(s.narration.strip() and not s.shots for s in script.sections):  # an older package: no picture description per phrase
            calllog.step("Pictures: the director describes a picture for every spoken phrase")
            directed, total = _direct_sections(script, kit.llm, avoid, missing_only=True)
            print(f"Picture director: {directed} of {total} sections described")
            save_directed(out_dir, script, avoid)
        if not script.reels:
            future = pool.submit(_write_reels, script, playbook_text, kit.writer, profile.reel_count, kit.llm, avoid)
        calls = lambda: kit.llm.calls + (kit.writer.calls if kit.writer is not kit.llm else 0)  # noqa: E731
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            issues = render_package(
                out_dir, script, sources, kit.voice, choose_finder(os.environ, args.cache, client), calls(),
                voice_cache=args.cache / "voice", find_image=image_finder(args.cache, client, profile, os.environ),
                find_map=map_finder(args.cache, client), find_ai=ai_finder(os.environ, args.cache, client, profile.max_ai_images, profile.ai_style or None),
                music=_music(args.profile, slugify(args.topic), profile.music_mood, args.cache),
                find_ai_reels=ai_finder(os.environ, args.cache, client, profile.max_ai_reel_images, profile.ai_style or None),
                long_pacing=profile.long_pacing, reel_pacing=profile.reel_pacing, cache_dir=args.cache,
                text_overlays=profile.text_overlays, reels_future=future, count_calls=calls, judge=kit.judge, avoid=avoid,
            )
    except Exception as e:
        return _fail(args.out, args.topic, e)
    finally:
        pool.shutdown(wait=True)  # never leave the writer running against a deleted folder
    return _finish(out_dir, issues, kit, started)


if __name__ == "__main__":
    sys.exit(main())
