import argparse
import json
import os
import sys
import time
import tomllib
from pathlib import Path

import httpx

from autopilot.footage import pexels_candidates, pick_clip, pixabay_candidates
from autopilot import aiimage, nasa
from autopilot.images import STILL_SECONDS, _words, pick_image
from autopilot.images import search as search_images
from autopilot.maps import map_clip
from autopilot.models import Clip
from autopilot.llm import Fallback, GeminiLLM
from autopilot.package import slugify
from autopilot.pipeline import load_package, make_video, music_track, render_package
from autopilot.voice import KokoroVoice

PLAYBOOK = Path(__file__).resolve().parents[2] / "playbook.md"  # the friend's shipping rules: the default
PROFILES = Path(__file__).resolve().parents[2] / "profiles"  # one rules file per niche, e.g. geography.md
MUSIC = Path(__file__).resolve().parents[2] / "music"  # the owner's tracks, one folder per niche


def load_settings(profile: str | None) -> dict:
    """The profile's voice and speed (profiles/<name>.toml) over today's defaults; no file means the defaults."""
    settings = {"voice": "af_heart", "speed": 1.0}
    path = PROFILES / f"{profile}.toml" if profile else None
    if path and path.is_file():
        settings |= tomllib.loads(path.read_text(encoding="utf-8"))
    return settings


def choose_finder(env, cache_dir: Path, client: httpx.Client):
    """find(query, section_words, used_clip_names) -> a new matching clip, or None."""
    if env.get("PIXABAY_API_KEY"):
        def search(query):
            return pixabay_candidates(query, cache_dir, env["PIXABAY_API_KEY"], client)
    elif env.get("PEXELS_API_KEY"):
        def search(query):
            return pexels_candidates(query, cache_dir, env["PEXELS_API_KEY"], client)
    else:
        print("No stock video key set: sections will use plain title cards.")
        return lambda query, words=frozenset(), used=frozenset(): None
    return lambda query, words=frozenset(), used=frozenset(): pick_clip(
        search(query), set(words), set(used), cache_dir, client, min_overlap=1
    )


def image_finder(cache_dir: Path, client: httpx.Client, profile: str | None = None):
    """find(query, words, used_names) -> a real photo, or None. Needs no key.

    Science tries NASA first, then Wikimedia Commons; every other niche uses Commons only.
    """
    sources = [nasa.search, search_images] if profile == "science" else [search_images]

    def find(query, words=frozenset(), used=frozenset()):
        for search in sources:
            clip = pick_image(search(query, cache_dir, client), set(words), set(used), cache_dir, client)
            if clip is not None:
                return clip
        return None

    return find


def map_finder(cache_dir: Path, client: httpx.Client):
    """find("Egypt") -> a map of the country, or None. A country's map may be used again, so used names are ignored."""
    return lambda query, words=frozenset(), used=frozenset(): map_clip(query, cache_dir, client)


MAX_AI_IMAGES = 30  # new pictures per run, to stay inside the free daily allowance


def ai_finder(env, cache_dir: Path, client: httpx.Client):
    """find(description) -> an AI illustration, or None. None itself (with a note) unless both Cloudflare variables are set."""
    account, token = env.get("CLOUDFLARE_ACCOUNT_ID"), env.get("CLOUDFLARE_AI_TOKEN")
    if not (account and token):
        print("No Cloudflare keys set: no AI illustrations.")
        return None
    made = []
    failures = []  # a run of failures in a row means Cloudflare is down: stop asking

    def find(query, words=frozenset(), used=frozenset()):
        fresh = not aiimage.path_for(query, cache_dir).exists()
        if fresh and len(made) >= MAX_AI_IMAGES:
            return None
        if len(failures) >= 2:
            return None
        path = aiimage.generate(query, cache_dir, client, account, token)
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
    return music_track(MUSIC / profile, slug) if profile else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot", description="Turn a topic into a YouTube video package.")
    parser.add_argument("topic")
    parser.add_argument("--url", action="append", default=[], help="a source page to use; repeat for more")
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--cache", type=Path, default=Path("cache"))
    parser.add_argument("--profile", help="niche rules to follow, e.g. geography, history, science (default: playbook.md)")
    parser.add_argument(
        "--from-package", type=Path, metavar="FOLDER",
        help="re-render a saved package's script (no research, no AI calls); the topic names the new folder",
    )
    parser.add_argument("--notes", type=Path, metavar="FILE", help="learned rules to append to the playbook")
    args = parser.parse_args(argv)

    if args.from_package:
        return _rerender(args)
    playbook = PLAYBOOK
    if args.profile:
        playbook = PROFILES / f"{args.profile}.md"
        if not playbook.is_file():
            names = ", ".join(sorted(p.stem for p in PROFILES.glob("*.md")))
            print(f"Unknown profile: {args.profile}. Available: {names}", file=sys.stderr)
            return 2
    playbook_text = playbook.read_text(encoding="utf-8")
    if args.notes:
        if not args.notes.is_file():
            print(f"Notes file not found: {args.notes}", file=sys.stderr)
            return 2
        playbook_text += "\n\n## Learned from the owner's decisions\n" + args.notes.read_text(encoding="utf-8")
    if not os.environ.get("GEMINI_API_KEY"):
        print("Missing environment variable: GEMINI_API_KEY", file=sys.stderr)
        return 2

    started = time.monotonic()
    key, cheap_model = os.environ["GEMINI_API_KEY"], os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest")
    llm = GeminiLLM(key, cheap_model)
    # the stronger model writes and edits; waits=() means one try, so an empty quota costs one call, then the cheap model takes over
    writer = Fallback(
        GeminiLLM(key, os.environ.get("GEMINI_WRITER_MODEL", "gemini-3-flash-preview"), waits=()),
        GeminiLLM(key, cheap_model),
    )
    settings = load_settings(args.profile)
    voice = KokoroVoice(settings["voice"], settings["speed"])
    try:
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            out_dir, issues = make_video(
                args.topic, args.url, args.out, args.cache, playbook_text, llm, voice,
                choose_finder(os.environ, args.cache, client), client, image_finder(args.cache, client, args.profile),
                writer=writer, find_map=map_finder(args.cache, client), find_ai=ai_finder(os.environ, args.cache, client),
                music=_music(args.profile, slugify(args.topic)),
            )
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        print(f"Run failed: {detail}", file=sys.stderr)
        folder = args.out / slugify(args.topic)
        if folder.is_dir():
            (folder / "issues.json").write_text(
                json.dumps([{"check": "run", "detail": detail}], indent=2), encoding="utf-8"
            )
        return 1
    print(f"Package: {out_dir}")
    print(f"AI calls: {llm.calls + writer.calls}")
    print(f"Minutes: {(time.monotonic() - started) / 60:.1f}")
    for issue in issues:
        print(f"Issue ({issue.check}): {issue.detail}")
    return 1 if issues else 0


def _rerender(args) -> int:
    started = time.monotonic()
    script, sources = load_package(args.from_package)
    out_dir = args.out / slugify(args.topic)
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        settings = load_settings(args.profile)
        issues = render_package(
            out_dir, script, sources, KokoroVoice(settings["voice"], settings["speed"]), choose_finder(os.environ, args.cache, client),
            voice_cache=args.cache / "voice", find_image=image_finder(args.cache, client, args.profile),
            find_map=map_finder(args.cache, client), find_ai=ai_finder(os.environ, args.cache, client),
            music=_music(args.profile, slugify(args.topic)),
        )
    print(f"Package: {out_dir}")
    print(f"Minutes: {(time.monotonic() - started) / 60:.1f}")
    for issue in issues:
        print(f"Issue ({issue.check}): {issue.detail}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
