"""Painted characters and places for a show, with Cloudflare Workers AI (FLUX.2 klein 4B, free daily allowance).

Consistency: each character is painted ONCE as a full-body master; every face is then redrawn FROM that master
(the master goes in as a reference image), so clothes, hair, build and style stay the same. Each face is checked
against the master (clothing colours) and repainted with a new seed if it drifted. Places are painted the same
way: the first place sets the look, and every later place gets it as a style reference.

Files (series/<show>/):
    characters/<key>/master.jpg, <face>.png (cut out, transparent background)
    places/<name>.jpg

Settings from the environment or .env: CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_AI_TOKEN (never printed).
Model ids and fields were checked on 19 December 2026: multipart form with "prompt", "width", "height", "seed",
and reference images as "input_image_0"... (the docs do not list these field names; tested against the service).
"""
import base64
import hashlib
import io
import json
import os
from pathlib import Path

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from autopilot import calllog, trace, usage

MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/" + MODEL
BACKDROP = "plain flat light-grey studio background, nothing else in the picture"
DRIFT = 0.35  # clothing-colour difference from the master above which a face is repainted


class PaintError(Exception):
    pass


def _setting(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name].strip()
    env = Path(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip().strip('"').strip("'")
    return ""


class Painter:
    def __init__(self, post=None):
        self.account, self.token = _setting("CLOUDFLARE_ACCOUNT_ID"), _setting("CLOUDFLARE_AI_TOKEN")
        self._post = post or (lambda url, **kw: httpx.post(url, timeout=240, **kw))
        self.calls = 0

    def paint(self, prompt: str, width: int, height: int, seed: int, refs: list[bytes] = ()) -> bytes:
        started, since = calllog.timed()
        asked = prompt + (f"\n[with {len(refs)} picture(s) to follow]" if refs else "")
        try:
            out = self._paint(prompt, width, height, seed, refs)
        except Exception as e:
            trace.ai("Paint a picture", "cloudflare", "flux-2-klein-4b", started, since(), False, asked, error=f"{type(e).__name__}: {e}")
            raise
        trace.ai("Paint a picture", "cloudflare", "flux-2-klein-4b", started, since(), True, asked, "[a picture]")
        return out

    def _paint(self, prompt: str, width: int, height: int, seed: int, refs: list[bytes] = ()) -> bytes:
        if not (self.account and self.token):
            raise PaintError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_AI_TOKEN are not set")
        files = {f"input_image_{i}": (f"ref{i}.jpg", b, "image/jpeg") for i, b in enumerate(refs)}
        usage.count("pictures")
        r = self._post(URL.format(account=self.account), headers={"Authorization": f"Bearer {self.token}"},
                       data={"prompt": prompt[:2000], "width": str(width), "height": str(height), "seed": str(seed)},
                       files=files or None)
        self.calls += 1
        if r.status_code != 200:
            raise PaintError(f"painting failed: HTTP {r.status_code}" + (" (daily allowance used up)" if r.status_code == 429 else ""))
        j = r.json()
        img = (j.get("result") or j).get("image")
        if not img:
            raise PaintError("painting failed: no image in the answer")
        return base64.b64decode(img)


def seed_for(*parts: str) -> int:
    return int(hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:8], 16) % 2_000_000_000


def jpeg(raw: bytes) -> bytes:
    buf = io.BytesIO()
    Image.open(io.BytesIO(raw)).convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


def cut_out(raw: bytes) -> Image.Image:
    """The figure on a transparent background: flood the plain backdrop in from the edges, soften the edge, trim."""
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = im.size
    probe = im.copy()
    key = (255, 0, 255)
    for xy in [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0), (0, h // 2), (w - 1, h // 2)]:
        if probe.getpixel(xy) != key:
            ImageDraw.floodfill(probe, xy, key, thresh=38)
    # gaps enclosed by the figure (between the legs, under an arm): backdrop-coloured patches big enough not to be detail
    back = np.array(im.getpixel((0, 0)), dtype=float)
    for y in range(12, h - 12, 20):
        for x in range(12, w - 12, 20):
            px = probe.getpixel((x, y))
            if px != key and np.abs(np.array(px, dtype=float) - back).sum() < 30:
                trial = probe.copy()
                ImageDraw.floodfill(trial, (x, y), key, thresh=30)
                grown = (np.array(trial) != np.array(probe)).any(axis=2).sum()
                if grown > 900:
                    probe = trial
    a = np.array(probe)
    alpha = np.where((a[..., 0] == 255) & (a[..., 1] == 0) & (a[..., 2] == 255), 0, 255).astype(np.uint8)
    mask = Image.fromarray(alpha).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.2))
    out = im.convert("RGBA")
    out.putalpha(mask)
    box = mask.point(lambda v: 255 if v > 20 else 0).getbbox()
    return out.crop(box) if box else out


def clothes_signature(fig: Image.Image) -> np.ndarray:
    """A coarse colour histogram of the lower 60% of the figure (clothes, not face), ignoring transparent pixels."""
    a = np.array(fig.convert("RGBA"))
    a = a[int(a.shape[0] * 0.4):]
    px = a[a[..., 3] > 128][:, :3] // 64
    if not len(px):
        return np.zeros(64)
    idx = px[:, 0] * 16 + px[:, 1] * 4 + px[:, 2]
    hist = np.bincount(idx, minlength=64).astype(float)
    return hist / hist.sum()


def drift(a: Image.Image, b: Image.Image) -> float:
    return float(np.abs(clothes_signature(a) - clothes_signature(b)).sum() / 2)


def master_prompt(description: str, look: str) -> str:
    return (f"Full-body character design, one person standing, facing the viewer, whole body from head to feet in frame, "
            f"{BACKDROP}. {description}. Art style: {look}. No text, no logo, no frame.")


def face_prompt(face: str, look: str) -> str:
    return (f"The same person as in the reference image: exactly the same face, hair, body, clothes, colours and art style "
            f"({look}), same full-body framing, {BACKDROP}. Change only the facial expression and body language: {face}.")


def paint_character(p: Painter, show_dir: Path, key: str, description: str, look: str, faces: list[str], log=print) -> dict:
    """Paints (or reuses) the master and every face of one character. Returns {face: path}."""
    folder = show_dir / "characters" / key
    folder.mkdir(parents=True, exist_ok=True)
    master = folder / "master.jpg"
    if not master.exists():
        log(f"paint: {key} master")
        master.write_bytes(jpeg(p.paint(master_prompt(description, look), 768, 1024, seed_for(key, description))))
    ref = master.read_bytes()
    base = cut_out(ref)
    out = {}
    for face in faces:
        path = folder / f"{face}.png"
        if not path.exists():
            if face == "neutral":
                base.save(path)
            else:
                best = None
                for attempt in range(3):
                    raw = p.paint(face_prompt(face, look), 768, 1024, seed_for(key, face, str(attempt)), [ref])
                    fig = cut_out(raw)
                    d = drift(base, fig)
                    log(f"paint: {key} {face} (try {attempt + 1}, drift {d:.2f})")
                    if best is None or d < best[0]:
                        best = (d, fig)
                    if d <= DRIFT:
                        break
                best[1].save(path)
        out[face] = path
    return out


def paint_place(p: Painter, show_dir: Path, name: str, description: str, look: str, log=print) -> Path:
    """A wide, empty place in the show's look; the first painted place is the style reference for the rest."""
    places = show_dir / "places"
    places.mkdir(parents=True, exist_ok=True)
    path = places / f"{name}.jpg"
    if path.exists():
        return path
    others = sorted(x for x in places.glob("*.jpg"))
    refs = [others[0].read_bytes()] if others else []
    style = " Match the art style, line work and colours of the reference image." if refs else ""
    prompt = (f"Wide establishing background for an animated series, an empty {description}, no people, eye-level view, "
              f"floor visible along the bottom, room to pan sideways. Art style: {look}.{style} No text.")
    log(f"paint: place {name}")
    path.write_bytes(jpeg(p.paint(prompt, 1536, 864, seed_for(name, description), refs)))
    return path


def auto_staging(ep: dict, places: Path, cast: dict | None = None) -> dict:
    """Who stands where, when no one placed them by hand: everyone who is ever in the scene gets a spot, spread across the
    room, and comes and goes as the script says. An older script without "start" has every speaker there throughout."""
    from autopilot.sitcom.stage import HEIGHT, load_place
    from autopilot.sitcom.voices import character
    key = lambda who: character(cast, who) if cast else str(who).split()[0].lower()  # noqa: E731  ("Shahana" stands as ammu)
    scenes, n = [], 0
    for sc in ep.get("scenes", []):
        who, moves = [key(w) for w in sc.get("start", [])], {"enter": {}, "exit": {}}
        for ln in sc.get("lines", []):
            for move, of in moves.items():
                if ln.get(move):
                    of[str(n)] = [key(w) for w in ln[move]]
            who += [k for k in (moves["enter"].get(str(n), []) if "start" in sc else [key(ln["who"])]) if k not in who]
            n += 1
        width = load_place(places / f"{sc['place']}.jpg").width
        first = len(sc["start"]) if "start" in sc else len(who)
        spots = who[:first - 1 if first else None:-1] + who[:first]  # who walks in stands on the left, where the bedroom's door is
        xs = {k: round(width * (i + 1) / (len(spots) + 1)) for i, k in enumerate(spots)}
        scenes.append({"place": sc["place"], "floor": round(HEIGHT * 0.96), "x": xs,
                       "start": [key(w) for w in sc["start"]] if "start" in sc else who, **moves})
    return {"_note": "automatic: from the script's own start, enter and exit, spread evenly", "scenes": scenes}


class PaintedFigure:
    """Same call shape as the code-drawn rigs: figure(expr, talk, left, right, blink=False) -> RGBA picture.
    The face picture for the expression (nearest available if missing); talking adds a small breathing bob."""

    def __init__(self, folder: Path, faces: list[str]):
        self.folder, self.faces = folder, faces
        self._cache: dict[str, Image.Image] = {}

    def _face(self, expr: str) -> Image.Image:
        name = expr if (self.folder / f"{expr}.png").exists() else "neutral"
        if name not in self._cache:
            self._cache[name] = Image.open(self.folder / f"{name}.png").convert("RGBA")
        return self._cache[name]

    def __call__(self, expr="neutral", talk=0.0, left="down", right="down", blink=False) -> Image.Image:
        im = self._face(expr)
        if talk:
            k = 1 + 0.012 * float(talk)
            im = im.resize((im.width, round(im.height * k)), Image.LANCZOS)
        return im
