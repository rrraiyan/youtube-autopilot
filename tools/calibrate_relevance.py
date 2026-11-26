"""Score every shot of saved packages: how well does the picture it got match the description it searched with?

Usage: uv run python tools/calibrate_relevance.py <package folder>... [--profile NAME]
Replays the shot choice offline (voices, downloads and AI pictures come from the cache; nothing is rendered), then writes
relevance.csv and relevance-sheet.jpg into each package folder and prints the model's speed.
Relative score = raw score minus the mean raw score of the same text against control pictures taken from other packages' shots.
"""
import argparse
import csv
import io
import os
import statistics
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import autopilot.pipeline as P  # noqa: E402
from autopilot import __main__ as cli  # noqa: E402
from autopilot import aiimage, relevance  # noqa: E402
from autopilot.images import STILL_SECONDS  # noqa: E402
from autopilot.models import Clip  # noqa: E402
from autopilot.profile import load_profile  # noqa: E402

CACHE = Path("cache")
STILLS = (".jpg", ".jpeg", ".png")
CONTROLS = 8


def load_env() -> dict:
    env = dict(os.environ)
    f = Path(".env")
    if f.is_file():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip("\"'"))
    return env


def guess_profile(script) -> str:
    tags = " ".join(script.tags).lower()
    for name in ("geography", "history", "science"):
        if name in tags:
            return name
    return "history"


def replay(folder: Path, profile: str, env: dict, client) -> list[dict]:
    """The shots of a saved package: start, description, picture and the time in it that was on screen."""
    script, sources = P.load_package(folder)
    settings = cli.load_settings(profile)

    class KokoroVoice:  # same class name as the real voice so the voice cache key matches
        name = f"{settings['voice']}@{settings['speed']}"

        def speak(self, text, out):
            raise RuntimeError("not in voice cache: " + text[:40])

    found = []
    orig = P._Footage.shot

    def shot(self, start, end, query, fallback, words, named=None, ai_ok=False):
        r = orig(self, start, end, query, fallback, words, named, ai_ok)
        found.append({"start": start, "end": end, "description": query, "picture": r.clip, "offset": r.offset})
        return r

    def ai_cached(query, words=frozenset(), used=frozenset()):  # only pictures already made; never calls Cloudflare
        path = aiimage.path_for(query, CACHE)
        return Clip(path, aiimage.CREDIT_URL, aiimage.CREDIT, STILL_SECONDS, frozenset(P._words(query))) if path.exists() else None

    saved = (P._Footage.shot, P.render_window, P.concat, P.check_media, P.mix_music, P.write_package)
    P._Footage.shot = shot
    P.render_window = lambda narration, a, b, shots, overlays, srt, out, **k: out.write_bytes(b"")
    P.concat = lambda parts, out: out.write_bytes(b"")
    P.check_media = lambda path: []
    P.mix_music = lambda *a, **k: None
    P.write_package = lambda *a, **k: None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            P.render_package(
                Path(tmp) / "pkg", script, sources, KokoroVoice(), cli.choose_finder(env, CACHE, client), voice_cache=CACHE / "voice",
                find_image=cli.image_finder(CACHE, client, load_profile(profile)), find_map=cli.map_finder(CACHE, client), find_ai=ai_cached,
            )
    finally:
        (P._Footage.shot, P.render_window, P.concat, P.check_media, P.mix_music, P.write_package) = saved
    return found


def picture_of(row) -> relevance.Image | None:
    path = row["picture"]
    if path is None:
        return None
    if path.suffix.lower() in STILLS:
        return path
    return relevance.frame_of(path, row["offset"] + (row["end"] - row["start"]) / 2)


def thumb(image, size=(224, 126)) -> Image.Image:
    im = Image.open(io.BytesIO(image) if isinstance(image, bytes) else image).convert("RGB")
    im.thumbnail(size)
    canvas = Image.new("RGB", size, (30, 30, 30))
    canvas.paste(im, ((size[0] - im.width) // 2, (size[1] - im.height) // 2))
    return canvas


def sheet(rows: list[dict], out: Path, columns: int = 5):
    w, h, cap = 224, 126, 62
    shown = sorted(rows, key=lambda r: r["raw"])
    lines = (len(shown) + columns - 1) // columns
    img = Image.new("RGB", (columns * (w + 6) + 6, lines * (h + cap + 6) + 6), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    for n, r in enumerate(shown):
        x, y = 6 + (n % columns) * (w + 6), 6 + (n // columns) * (h + cap + 6)
        img.paste(thumb(r["_image"]), (x, y))
        draw.text((x, y + h + 1), f"#{r['shot']} raw {r['raw']:.3f}  rel {r['relative']:+.3f}", fill=(200, 0, 0))
        draw.text((x, y + h + 13), "\n".join(textwrap.wrap(r["description"], 38)[:4]), fill=(0, 0, 0))
    img.save(out, quality=88)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+", type=Path)
    ap.add_argument("--profile", help="profile for all folders (default: guessed from each script's tags)")
    args = ap.parse_args()
    env = load_env()
    packages = {}
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        for folder in args.folders:
            script, _ = P.load_package(folder)
            profile = args.profile or guess_profile(script)
            print(f"{folder.name}: replaying shots with profile {profile}")
            rows = replay(folder, profile, env, client)
            for n, r in enumerate(rows):
                r["shot"] = n
                r["_image"] = picture_of(r)
            packages[folder] = [r for r in rows if r["_image"] is not None]
            print(f"  {len(rows)} shots, {len(packages[folder])} with a picture")

    t = time.time()
    ready = relevance._load()
    load_s = time.time() - t
    if ready is None:
        print("The relevance model could not load; nothing to score.")
        return 1

    # controls: pictures from the other packages' shots (other topics), spread evenly
    pool = [(f, r) for f, rows in packages.items() for r in rows]
    images = 0
    spent = 0.0
    for folder, rows in packages.items():
        others = [r["_image"] for f, r in pool if f != folder] or [r["_image"] for _, r in pool]
        controls = others[:: max(1, len(others) // CONTROLS)][:CONTROLS]
        for r in rows:
            t = time.time()
            both = relevance.score(r["description"], [r["_image"], *controls])
            spent += time.time() - t
            images += 1 + len(controls)
            r["raw"] = both[0]
            r["relative"] = relevance.margin(both[0], both[1:])
        with open(folder / "relevance.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["shot", "start", "description", "picture", "raw", "relative"])
            for r in rows:
                w.writerow([r["shot"], f"{r['start']:.1f}", r["description"], r["picture"].name, f"{r['raw']:.4f}", f"{r['relative']:.4f}"])
        sheet(rows, folder / "relevance-sheet.jpg")
        print(f"{folder}: {len(rows)} shots, raw median {statistics.median(r['raw'] for r in rows):.3f}; wrote relevance.csv, relevance-sheet.jpg")
    print(f"model load {load_s:.1f}s (weights cached), {1000 * spent / max(images, 1):.0f} ms per image on this CPU ({images} images)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
