import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

from autopilot.footage import pexels_candidates, pick_clip, pixabay_candidates
from autopilot import aiimage, archives, calllog, nasa
from autopilot.images import STILL_SECONDS, _words, pick_image
from autopilot.images import search as search_images
from autopilot.maps import map_clip
from autopilot.models import Clip
from autopilot.judge import PictureJudge
from autopilot.providers import OPENROUTER_VISION_BACKUP, build_models, check_models, openrouter_vision
from autopilot.llm import GeminiLLM, TryEach, tiny_jpeg
from autopilot.package import slugify
from autopilot.pipeline import load_package, make_video, music_track, render_package
from autopilot.profile import Profile, load_profile
from autopilot.voice import GeminiVoice, KokoroVoice, VoiceSlot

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

    def find(query, words=frozenset(), used=frozenset(), tall=None, avoid=()):
        return (pick_clip(search(query, tall), set(words), set(used), cache_dir, client, min_overlap=1, describe=query, tall=tall, avoid=tuple(avoid))
                or archive(query, words, used, tall, *([avoid] if avoid else [])))

    return find


def make_voice(profile: Profile, env=None) -> VoiceSlot:
    """The profile's voice order: its Gemini models (when there is a key), then Kokoro, which is only built if it is needed."""
    env = os.environ if env is None else env
    key = env.get("GEMINI_API_KEY")
    gemini = [GeminiVoice(key, e, profile.gemini_voice, profile.style_tags) for e in profile.engines if e != "kokoro"] if key else []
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

    def find(query, words=frozenset(), used=frozenset(), tall=None, avoid=()):
        for search in sources:
            clip = pick_image(search(query, cache_dir, client), set(words), set(used), cache_dir, client, describe=query, tall=tall, avoid=tuple(avoid))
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


def ai_finder(env, cache_dir: Path, client: httpx.Client, limit: int | None = None, style: str | None = None):
    """find(description) -> an AI illustration, or None. None itself (with a note) unless both Cloudflare variables are set.

    At most `limit` new pictures per finder (the profile's max_ai_images; default MAX_AI_IMAGES).
    """
    limit = MAX_AI_IMAGES if limit is None else limit
    account, token = env.get("CLOUDFLARE_ACCOUNT_ID"), env.get("CLOUDFLARE_AI_TOKEN")
    if not (account and token):
        print("No Cloudflare keys set: no AI illustrations.")
        return None
    made = []
    failures = []  # a run of failures in a row means Cloudflare is down: stop asking

    def find(query, words=frozenset(), used=frozenset()):
        fresh = not aiimage.path_for(query, cache_dir, style).exists()
        if fresh and len(made) >= limit:
            return None
        if len(failures) >= 2:
            return None
        path = aiimage.generate(query, cache_dir, client, account, token, style)
        if path is None:
            failures.append(query)
            return None
        failures.clear()
        if fresh:
            made.append(path)
        return Clip(path, aiimage.CREDIT_URL, aiimage.CREDIT, STILL_SECONDS, frozenset(_words(query)))

    return find


def _music(profile: str | None, slug: str) -> Path | None:
    """The track in music/<profile>/ for this video, if the owner has put any there."""
    folder = Path(os.environ["AUTOPILOT_MUSIC"]) if os.environ.get("AUTOPILOT_MUSIC") else MUSIC
    return music_track(folder / profile, slug) if profile else None


DEFAULT_WRITERS = "gemini-3.8-flash,gemini-3.7-flash,gemini-3.6-flash,gemini-3-flash-preview"
DEFAULT_CHEAP = "gemini-3.5-flash-lite,gemini-flash-lite-latest"


def _names(env, var: str, default: str, *old: str) -> list[str]:
    """A comma list of model names from `var`; when it is unset, the older single-name settings in `old` (if any are set), else `default`."""
    text = env.get(var)
    if not text:
        text = ",".join(env[o] for o in old if env.get(o)) or default
    return [n.strip() for n in text.split(",") if n.strip()]


def _make_judge(key: str, cheap_names: list[str], env=os.environ) -> PictureJudge | None:
    """A picture judge on every vision model that answers a tiny picture, in order: the Gemini cheap models, then the OpenRouter
    ones (Nemotron VL, Gemma 4 31B; 50 free calls a day between them). Each judge call goes to the first; when it fails, the
    same call goes to the next (17 Dec: a 503 used to leave a batch unjudged). None (the normal check only) when none answers."""
    models = [GeminiLLM(key, m, role="judge", timeout=60) for m in cheap_names]
    models += [m for m in (openrouter_vision(env), openrouter_vision(env, model=OPENROUTER_VISION_BACKUP)) if m is not None]
    alive = [m for m, ok in zip(models, check_models(models, jpeg=tiny_jpeg())) if ok]
    if not alive:
        print("Pictures use the normal check only: no model answered a picture check")
        return None
    only_openrouter = all(getattr(m, "provider", None) is not None and getattr(m.provider, "name", "") == "openrouter" for m in alive)
    print(f"Picture judge: {' then '.join(m.model for m in alive)}")
    return PictureJudge(TryEach(alive), **({"max_calls": OPENROUTER_JUDGE_CALLS} if only_openrouter else {}))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot", description="Turn a topic into a YouTube video package.")
    parser.add_argument("topic")
    parser.add_argument("--url", action="append", default=[], help="a source page to use; repeat for more")
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--cache", type=Path, default=Path("cache"))
    parser.add_argument("--profile", help="profile folder under profiles/ to follow, e.g. geography (default: playbook.md)")
    parser.add_argument(
        "--from-package", type=Path, metavar="FOLDER",
        help="re-render a saved package's script (no research, no AI calls); the topic names the new folder",
    )
    parser.add_argument("--notes", type=Path, metavar="FILE", help="learned rules to append to the playbook")
    args = parser.parse_args(argv)

    if args.from_package:
        return _rerender(args)
    profile = load_profile(args.profile)
    playbook_text = profile.brief()
    if args.notes:
        if not args.notes.is_file():
            print(f"Notes file not found: {args.notes}", file=sys.stderr)
            return 2
        playbook_text += "\n\n## Learned from the owner's decisions\n" + args.notes.read_text(encoding="utf-8")
    if not os.environ.get("GEMINI_API_KEY"):
        print("Missing environment variable: GEMINI_API_KEY", file=sys.stderr)
        return 2

    started = time.monotonic()
    key = os.environ["GEMINI_API_KEY"]
    calllog.LOG.clear()
    calllog.capture()  # every printed line also goes to run_log.txt in the package
    calllog.step("Checking which AI models answer")
    # Which Gemini models, best first: the first of each list that answers the preflight below writes (or checks); the later ones
    # back it up. GEMINI_WRITER_MODEL / GEMINI_WRITER_BACKUP / GEMINI_MODEL, when set and the new lists are not, still work.
    writer_names = _names(os.environ, "GEMINI_WRITER_MODELS", DEFAULT_WRITERS, "GEMINI_WRITER_MODEL", "GEMINI_WRITER_BACKUP")
    cheap_names = _names(os.environ, "GEMINI_CHEAP_MODELS", DEFAULT_CHEAP, "GEMINI_MODEL")
    # waits=(10,) for the writer: a 503 ("high demand", often gone in seconds) or a per-minute 429 gets one more try, then the next
    # model takes over. Timeouts: the writer thinks before it answers and is slow when Gemini is busy (16 Dec: 66 s for a tiny
    # question), so 300 s; checks and the picture judge get 60 s; a timeout is not retried on the same model.
    gemini_writer = [GeminiLLM(key, m, role="writer", timeout=300, waits=(10,)) for m in writer_names]
    gemini_cheap = [GeminiLLM(key, m, role="checks", timeout=60) for m in cheap_names]
    # other providers from .env (Nemotron on NVIDIA, Groq, OpenRouter, any OpenAI-style API): see providers.py.
    # The preflight sends each model one tiny call at the start (about 8 calls in all, plus 1-2 with a picture for the judge).
    llm, writer, extra = build_models(os.environ, gemini_cheap, gemini_writer, preflight=True)
    if extra:
        print(f"Other AI providers: {', '.join(extra)}")
    judge = _make_judge(key, cheap_names, os.environ)
    voice = make_voice(profile)
    try:
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            out_dir, issues = make_video(
                args.topic, args.url, args.out, args.cache, playbook_text, llm, voice,
                choose_finder(os.environ, args.cache, client), client, image_finder(args.cache, client, profile, os.environ),
                writer=writer, find_map=map_finder(args.cache, client),
                find_ai=ai_finder(os.environ, args.cache, client, profile.max_ai_images, profile.ai_style or None),
                music=_music(args.profile, slugify(args.topic)),
                reels=True, find_ai_reels=ai_finder(os.environ, args.cache, client, profile.max_ai_reel_images, profile.ai_style or None),
                long_pacing=profile.long_pacing, reel_pacing=profile.reel_pacing, concept=profile.concept,
                reel_count=profile.reel_count, text_overlays=profile.text_overlays,
                judge=judge, director=True,  # the cheap model only: better descriptions, then a look at the chosen pictures
            )
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        print(calllog.LOG.table())
        print(f"Run failed: {detail}", file=sys.stderr)
        folder = args.out / slugify(args.topic)
        if folder.is_dir():
            (folder / "issues.json").write_text(
                json.dumps([{"check": "run", "detail": detail}], indent=2), encoding="utf-8"
            )
            calllog.LOG.write(folder)
            calllog.save_run_log(folder)
        return 1
    print(f"Package: {out_dir}")
    print(f"AI calls: {llm.calls + writer.calls}")
    print(calllog.LOG.table())
    print(f"Minutes: {(time.monotonic() - started) / 60:.1f}")
    _print_fallbacks(out_dir)
    _print_qa(out_dir)
    for issue in issues:
        print(f"Issue ({issue.check}): {issue.detail}")
    calllog.save_run_log(out_dir)
    return 1 if issues else 0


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


def _print_qa(out_dir: Path) -> None:
    """Run the quality checks on the finished package and print what they find. Never fails or blocks the run, and never changes
    the exit code or issues.json (the engine reads those): `python -m autopilot.qa <folder>` writes the list into issues.json."""
    if not (out_dir / "video.mp4").is_file():
        return  # the script stopped at its checks: nothing was rendered
    try:
        from autopilot import qa
        found = qa.check_package(out_dir)
    except Exception as e:
        print(f"QA checks skipped: {type(e).__name__}: {e}")
        return
    print(f"QA: {len(found)} note(s)")
    for issue in found:
        print(f"QA ({issue.check}): {issue.detail}")


def _rerender(args) -> int:
    started = time.monotonic()
    script, sources = load_package(args.from_package)
    out_dir = args.out / slugify(args.topic)
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        profile = load_profile(args.profile)
        issues = render_package(
            out_dir, script, sources, make_voice(profile), choose_finder(os.environ, args.cache, client),
            voice_cache=args.cache / "voice", find_image=image_finder(args.cache, client, profile, os.environ),
            find_map=map_finder(args.cache, client), find_ai=ai_finder(os.environ, args.cache, client, profile.max_ai_images, profile.ai_style or None),
            music=_music(args.profile, slugify(args.topic)),
            find_ai_reels=ai_finder(os.environ, args.cache, client, profile.max_ai_reel_images, profile.ai_style or None),
            long_pacing=profile.long_pacing, reel_pacing=profile.reel_pacing, cache_dir=args.cache,
            text_overlays=profile.text_overlays,
        )
    print(f"Package: {out_dir}")
    print(f"Minutes: {(time.monotonic() - started) / 60:.1f}")
    _print_fallbacks(out_dir)
    _print_qa(out_dir)
    for issue in issues:
        print(f"Issue ({issue.check}): {issue.detail}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
