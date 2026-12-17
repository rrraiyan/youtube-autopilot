"""Does a picture show what the narration describes? A small CLIP model scores text against pictures on the CPU.

Every function returns None when the model cannot load (no internet, package missing): the caller then falls back to
word matching. Nothing here raises.
"""
import hashlib
import io
import re
from concurrent.futures import ThreadPoolExecutor
import subprocess
import threading
from pathlib import Path

import httpx
from imageio_ffmpeg import get_ffmpeg_exe

from autopilot import calllog
from autopilot.research import CONTACT_AGENT, PLAIN_AGENT

MODEL = "ViT-B-32"
WEIGHTS = "laion2b_s34b_b79k"  # MIT licence on the model card; the open_clip code is MIT too
MODELS_DIR = Path(__file__).resolve().parents[2] / "cache" / "models"

MIN_RELEVANCE = 0.20  # raw score; on 251 real shots it kept 182 of 182 right pictures and let 3 of 51 wrong ones through

# shortcut: the text check compares two CLIP scores and is not calibrated; calibrate with tools/calibrate_relevance.py once pictures with text are labelled.
TEXT_PROBE = "a picture of written words: a sign, a screen, a caption or a page of text"
TEXT_SUBJECTS = frozenset("map sign signs scroll scrolls manuscript manuscripts inscription inscriptions letter letters book books newspaper poster document documents papyrus tablet tablets page pages text writing screen maps screens posters newspapers texts treaty treaties charter parchment codex chart charts diagram hieroglyph hieroglyphs cuneiform stele plaque bible carta coin coins stamp stamps banknote banknotes graffiti calligraphy headline headlines label labels".split())

Image = Path | bytes
TOP = 8  # candidates scored per batch: the best by word match
MAX_LOOK = 16  # candidates looked at per choice: a second batch only when no item of the first passed
PREVIEW_WORKERS = 8
PREVIEW_TIMEOUT = 10.0  # seconds per preview request
STATS = {"scored": 0, "rejected": 0, "unjudged": 0}  # candidates looked at in this run, those turned away, those with no usable preview
_LOCK = threading.Lock()  # guards the first model load and the STATS updates (never held while scoring)
_state: dict = {}  # "model" -> (model, preprocess, tokenizer) once loaded, or None after a failed load


def _load():
    with _LOCK:
        if "model" not in _state:
            try:
                import open_clip
                import torch

                model, _, preprocess = open_clip.create_model_and_transforms(
                    MODEL, pretrained=WEIGHTS, cache_dir=str(MODELS_DIR)
                )
                model.eval()
                _state["model"] = (model, preprocess, open_clip.get_tokenizer(MODEL), torch)
            except Exception as e:  # missing package, no network, corrupt download
                reason = f"{type(e).__name__}: {e}"[:300]
                print(f"WARNING: picture relevance model not available ({reason}); pictures are chosen by word matching only, unscored.")
                _state["model"] = None
                _state["reason"] = reason
        return _state["model"]


def _count(**deltas: int) -> None:
    with _LOCK:
        for k, v in deltas.items():
            STATS[k] += v


def status() -> dict:
    """{"available": True} when the picture-check model loads, else {"available": False, "reason": why}."""
    if _load() is not None:
        return {"available": True}
    return {"available": False, "reason": _state.get("reason", "model not loaded")}


def _open(image: Image):
    from PIL import Image as PILImage

    return PILImage.open(io.BytesIO(image) if isinstance(image, bytes) else image).convert("RGB")


def _embed_images(images: list[Image]):
    model, preprocess, _, torch = _load()
    batch = torch.stack([preprocess(_open(i)) for i in images])
    with torch.no_grad():
        v = model.encode_image(batch)
    return v / v.norm(dim=-1, keepdim=True)


def _embed_text(text: str):
    model, _, tokenize, torch = _load()
    with torch.no_grad():
        v = model.encode_text(tokenize([text]))
    return v / v.norm(dim=-1, keepdim=True)


def score(text: str, images: list[Image]) -> list[float] | None:
    """Cosine similarity of the text to each picture (typically 0.15 to 0.35 for CLIP); None if the model is unavailable.
    An unreadable picture makes the whole call return None."""
    if not images:
        return []
    try:
        if _load() is None:
            return None
        sims = _embed_images(images) @ _embed_text(text).T
        return [float(x) for x in sims.squeeze(1)]
    except Exception as e:
        print(f"Relevance scoring failed ({type(e).__name__}); using word matching.")
        with _LOCK:
            first, _state["score_failed"] = not _state.get("score_failed"), True
        if first:  # said once per run, not once per picture
            calllog.degrade("relevance", f"picture scoring failed ({type(e).__name__}: {str(e)[:100]}); pictures that fail to score are chosen by word matching")
        return None


def relative(text: str, image: Image, controls: list[Image]) -> float | None:
    """The picture's score minus the mean score of the same text against unrelated control pictures."""
    if not controls:
        return None
    both = score(text, [image, *controls])
    return None if both is None else margin(both[0], both[1:])


FOCUS_GAIN = 0.01  # a part of a picture must score this much above the whole picture to be worth cropping to


def focus(text: str, image: Path, vertical: bool = False) -> tuple[float, float, float, float] | None:
    """The part of a picture that shows `text` best, as a crop box (x, y, width, height) in fractions of the picture, or None.

    Three overlapping windows slide along the picture's long side (80% of it; 50% for a vertical video's tall frame) and are scored
    against the whole picture. None when the model is unavailable, the picture cannot be read, or no window beats the whole picture
    by FOCUS_GAIN: the caller then keeps the centre. Never raises.
    """
    try:
        whole = _open(image)
        w, h = whole.size
        along_x = w >= h
        if vertical and not along_x:
            return None  # a tall picture already fills a tall frame
        share = 0.5 if vertical else 0.8
        boxes = [((p, 0.0, share, 1.0) if along_x else (0.0, p, 1.0, share)) for p in (0.0, round((1 - share) / 2, 4), round(1 - share, 4))]
        parts = []
        for x, y, bw, bh in boxes:
            buf = io.BytesIO()
            whole.crop((round(x * w), round(y * h), round((x + bw) * w), round((y + bh) * h))).save(buf, "JPEG")
            parts.append(buf.getvalue())
        scores = score(text, [image, *parts])
        if scores is None:
            return None
        best = max(range(len(boxes)), key=lambda n: scores[n + 1])
        return boxes[best] if scores[best + 1] - scores[0] >= FOCUS_GAIN else None
    except Exception:
        return None


def margin(own: float, control_scores: list[float]) -> float:
    return own - sum(control_scores) / len(control_scores)


def frame_of(video: Path, at: float) -> bytes | None:
    """One frame of a video clip as JPEG bytes (the project's FFmpeg); None if it cannot be read."""
    try:
        r = subprocess.run(
            [get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, at):.3f}", "-i",
             str(video), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
            capture_output=True,
        )
    except Exception:
        return None
    return r.stdout if r.returncode == 0 and r.stdout else None


def reset_stats() -> None:
    with _LOCK:
        STATS.update(scored=0, rejected=0, unjudged=0)
        _state.pop("score_failed", None)


def _preview(url: str, cache_dir: Path, client: httpx.Client) -> Path | None:
    """A small preview picture saved under cache/previews; None when it cannot be fetched."""
    if not url:
        return None
    path = cache_dir / "previews" / f"{hashlib.sha1(url.encode('utf-8')).hexdigest()}.jpg"
    try:
        if not path.exists():
            # one try, no waiting: a preview that is refused (429) is simply not judged, so a busy site never stalls the run
            wiki = httpx.URL(url).host.endswith(("wikipedia.org", "wikimedia.org"))
            d = client.get(url, headers={"User-Agent": CONTACT_AGENT if wiki else PLAIN_AGENT}, timeout=PREVIEW_TIMEOUT)
            d.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + f".{threading.get_ident()}.part")
            part.write_bytes(d.content)
            part.replace(path)
        return path
    except (httpx.HTTPError, OSError, ValueError):
        return None


def _without_text_pictures(text: str, passing: list[tuple[int, float]], previews: list) -> list[tuple[int, float]]:
    """`passing` (item index, description score) pairs minus those whose preview looks more like writing than like `text`.
    Skipped (all kept) when `text` is itself about text or the model gives no probe scores."""
    if not passing or TEXT_SUBJECTS.intersection(re.findall(r"[a-z]+", text.lower())):
        return passing
    probe = score(TEXT_PROBE, [previews[n] for n, _ in passing])
    if probe is None:
        return passing
    kept = [(n, x) for (n, x), t in zip(passing, probe) if not t > x]
    _count(rejected=len(passing) - len(kept))
    return kept


def _without_avoided(passing: list[tuple[int, float]], previews: list, avoid) -> list[tuple[int, float]]:
    """`passing` (item index, description score) pairs minus those whose preview scores higher for any `avoid` term than for
    the description (the things the description's words could wrongly bring up, e.g. "lemon" for "lime"). A term the model
    cannot score is ignored."""
    if not passing or not avoid:
        return passing
    images = [previews[n] for n, _ in passing]
    gone = [False] * len(passing)
    for term in avoid:
        seen = score(term, images)
        if seen is not None:
            gone = [g or a > x for g, a, (_, x) in zip(gone, seen, passing)]
    kept = [p for p, g in zip(passing, gone) if not g]
    _count(rejected=len(passing) - len(kept))
    return kept


def clears(text: str, image: Path, avoid=()) -> bool:
    """Whether a picture file shows `text`: its score reaches MIN_RELEVANCE and no `avoid` term scores higher. True when the
    model is unavailable or cannot read the picture (the caller then keeps today's choice). Never raises."""
    try:
        own = score(text, [image])
        if own is None:
            return True
        return own[0] >= MIN_RELEVANCE and bool(_without_avoided([(0, own[0])], [image], avoid))
    except Exception:
        return True


def thumbnail(path: Path, at: float = 0.0, size: int = 384) -> bytes | None:
    """A JPEG of a picture (or, for a video, the frame `at` seconds in) with its long side at most `size` pixels; None if unreadable."""
    try:
        from PIL import Image as PILImage

        if path.suffix.lower() in (".jpg", ".jpeg", ".png"):
            im = _open(path)
        else:
            frame = frame_of(path, at) or frame_of(path, 0.0)
            if frame is None:
                return None
            im = _open(frame)
        im.thumbnail((size, size), PILImage.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        return buf.getvalue()
    except Exception:
        return None


def shows_text(text: str, image: Path) -> bool:
    """True when the picture looks more like written words than like `text` (the check found pictures get). False when unsure."""
    try:
        _open(image)  # an unreadable picture is "unsure"
        own = score(text, [image])  # score takes a file or bytes, not an opened picture
        return own is not None and not _without_text_pictures(text, [(0, own[0])], [image])
    except Exception:
        return False


def _look(text: str, items: list, preview_of, cache_dir: Path, client: httpx.Client, avoid=()) -> tuple[list[tuple], list]:
    """Fetch and score one batch: (the (item, score) pairs that passed, the items with no usable preview or score)."""
    with ThreadPoolExecutor(PREVIEW_WORKERS) as pool:
        previews = list(pool.map(lambda i: _preview(preview_of(i), cache_dir, client), items))
    have = [n for n, p in enumerate(previews) if p is not None]
    if not have:
        _count(unjudged=len(items))
        return [], list(items)
    scores = score(text, [previews[n] for n in have])
    if scores is None and len(have) > 1:  # one unreadable preview must not switch the check off for the others
        scores = [(score(text, [previews[n]]) or [None])[0] for n in have]
        scores = None if all(x is None for x in scores) else scores
    if scores is None:
        _count(unjudged=len(items))
        return [], list(items)
    by_item: list[float | None] = [None] * len(items)
    for n, x in zip(have, scores):
        by_item[n] = x
    judged = [x for x in by_item if x is not None]
    _count(scored=len(judged), rejected=sum(x < MIN_RELEVANCE for x in judged), unjudged=len(items) - len(judged))
    passing = _without_text_pictures(text, [(n, x) for n, x in enumerate(by_item) if x is not None and x >= MIN_RELEVANCE], previews)
    passing = _without_avoided(passing, previews, avoid)
    return [(items[n], x) for n, x in passing], [i for i, x in zip(items, by_item) if x is None]


def gate(text: str, items: list, preview_of, cache_dir: Path, client: httpx.Client, avoid=()) -> list | None:
    """The items whose preview shows `text`, best score first (ties keep the given order).

    The first TOP items are looked at, their previews fetched side by side; only when none of them passes, the next TOP, up to MAX_LOOK items in all. Items below MIN_RELEVANCE, that look more like writing, or that score higher for any `avoid` term than for `text`, are dropped. An item with no usable preview is not judged (counted in STATS): it only follows scored items that passed, and is never chosen when none did.
    None when nothing could be scored (model unavailable): the caller then keeps today's choice.
    """
    if _load() is None:
        return None
    items = items[:MAX_LOOK]
    kept: list[tuple] = []
    unjudged: list = []
    for start in range(0, len(items), TOP):
        passed, bare = _look(text, items[start:start + TOP], preview_of, cache_dir, client, avoid)
        kept += passed
        unjudged += bare
        if kept:
            break
    kept.sort(key=lambda t: -t[1])
    return [i for i, _ in kept] + (unjudged if kept else [])
