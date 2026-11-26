import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

from autopilot.footage import find_clip, find_clip_pixabay
from autopilot.llm import GeminiLLM
from autopilot.package import slugify
from autopilot.pipeline import make_video
from autopilot.voice import KokoroVoice

PLAYBOOK = Path(__file__).resolve().parents[2] / "playbook.md"


def choose_finder(env, cache_dir: Path, client: httpx.Client):
    if env.get("PIXABAY_API_KEY"):
        return lambda query, seconds, avoid: find_clip_pixabay(
            query, seconds, cache_dir, env["PIXABAY_API_KEY"], client, avoid=avoid
        )
    if env.get("PEXELS_API_KEY"):
        return lambda query, seconds, avoid: find_clip(
            query, seconds, cache_dir, env["PEXELS_API_KEY"], client, avoid=avoid
        )
    print("No stock video key set: sections will use plain title cards.")
    return lambda query, seconds, avoid: None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot", description="Turn a topic into a YouTube video package.")
    parser.add_argument("topic")
    parser.add_argument("--url", action="append", default=[], help="a source page to use; repeat for more")
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument("--cache", type=Path, default=Path("cache"))
    args = parser.parse_args(argv)

    if not os.environ.get("GEMINI_API_KEY"):
        print("Missing environment variable: GEMINI_API_KEY", file=sys.stderr)
        return 2

    started = time.monotonic()
    llm = GeminiLLM(os.environ["GEMINI_API_KEY"], os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest"))
    voice = KokoroVoice()
    try:
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            out_dir, issues = make_video(
                args.topic, args.url, args.out, args.cache, PLAYBOOK.read_text(encoding="utf-8"), llm, voice,
                choose_finder(os.environ, args.cache, client), client,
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
    print(f"AI calls: {llm.calls}")
    print(f"Minutes: {(time.monotonic() - started) / 60:.1f}")
    for issue in issues:
        print(f"Issue ({issue.check}): {issue.detail}")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
