"""Consistent AI pictures for story mode: Cloudflare FLUX.2 klein with reference images, a disk cache, and a Gemini vision check.

Every shot is made, looked at by a vision model (figure count, outfit colours, scale, no human skin, no cartoon face),
and made once more with a new seed if it fails. The better of the two is kept and the verdicts are returned for the metadata.
Keys are never printed or put in an error.
"""
import base64
import hashlib
import io
import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from PIL import Image

from autopilot import usage

FLUX_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
FLUX_URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/" + FLUX_MODEL
VISION_MODEL = "gemini-flash-latest"
VISION_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
WIDTH, HEIGHT, STEPS = 768, 1344, 4
MAX_IMAGE_CALLS = 35


class ImageBudget(Exception):
    """The run's allowance of paid picture calls is used up."""


def file_hash(path: Path) -> str:
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def cache_key(model: str, prompt: str, ref_hashes: list[str], seed: int) -> str:
    return hashlib.sha1(json.dumps([model, prompt, list(ref_hashes), seed]).encode("utf-8")).hexdigest()


class FluxClient:
    """FLUX.2 klein through Cloudflare Workers AI. `calls` counts requests made (cache hits are free); `limit` caps them."""

    def __init__(self, account_id: str, token: str, cache_dir: Path, limit: int = MAX_IMAGE_CALLS,
                 client: httpx.Client | None = None, sleep=time.sleep):
        self._account, self._token, self._cache = account_id, token, Path(cache_dir)
        self._client, self._sleep, self.limit, self.calls, self.hits = client or httpx.Client(timeout=180), sleep, limit, 0, 0
        self._lock = threading.Lock()  # shots are made on several threads

    def path_for(self, prompt: str, refs: list[Path], seed: int) -> Path:
        return self._cache / f"{cache_key(FLUX_MODEL, prompt, [file_hash(r) for r in refs], seed)}.jpg"

    def generate(self, prompt: str, refs: list[Path], seed: int) -> Path:
        path = self.path_for(prompt, refs, seed)
        if path.exists():
            self.hits += 1
            return path
        fields = {"prompt": prompt, "width": str(WIDTH), "height": str(HEIGHT), "steps": str(STEPS), "seed": str(seed)}
        for wait in (5, 15, 40, None):  # concurrent requests can get a 429: back off and retry
            with self._lock:
                if self.calls >= self.limit:
                    raise ImageBudget(f"image call limit of {self.limit} reached")
                self.calls += 1
            files = {k: (None, v) for k, v in fields.items()}
            for i, ref in enumerate(refs[:2]):  # two references worked; more is untested
                files[f"input_image_{i}"] = (Path(ref).name, Path(ref).read_bytes(), "image/jpeg")
            try:
                usage.count("pictures")
                r = self._client.post(FLUX_URL.format(account=self._account), headers={"Authorization": f"Bearer {self._token}"}, files=files)
            except httpx.HTTPError as e:
                raise RuntimeError(f"picture request failed ({type(e).__name__})") from None
            if "daily free allocation" in r.text:
                raise RuntimeError("Cloudflare daily free allocation used up")
            if (r.status_code == 429 or r.status_code >= 500) and wait is not None:
                self._sleep(wait)
                continue
            break
        if r.status_code != 200:
            raise RuntimeError(f"picture request failed: HTTP {r.status_code}")
        try:
            body = r.json()
            data = base64.b64decode((body.get("result") or body)["image"])
            image = Image.open(io.BytesIO(data)).convert("RGB")
        except Exception:
            raise RuntimeError("picture answer had no usable image") from None
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        image.save(part, "JPEG", quality=93)
        part.replace(path)
        return path


# ---------- vision check ----------

CHECK_PROMPT = """You are checking one AI picture meant to show carved, painted wooden figurines (toy-like wooden puppets with ball joints).
Expected figures in this picture: {count}.{outfits}
Look at the picture and answer with JSON only:
{{"figure_count": <how many figurines or human-like figures are visible, partial ones at the edge included>,
"outfits_match": <true if every visible figure wears the expected outfit and colours; true when none are expected>,
"scale_ok": <true if every figure is plausibly human-sized in its scene and stands on the floor or ground; false if tiny, giant, or standing on a table or furniture>,
"human_skin": <true if any real human skin, human hand or realistic human face is visible; figures must be wood>,
"cartoon_face": <true if a figure has a smiling mouth, big cartoon eyes, an emoji-like or realistic human face; small painted dot eyes and simple painted marks are fine>,
"notes": "<one short sentence>"}}"""


@dataclass
class Expect:
    count: int = 0
    outfits: list[str] = field(default_factory=list)  # "Elias: dark navy wool coat, grey knit flat cap"


def failures(verdict: dict | None, expect: Expect) -> list[str]:
    """The criteria a verdict fails; empty when it passes. None (no verdict) fails nothing: an unchecked picture is not rerolled."""
    if not verdict:
        return []
    out = []
    if int(verdict.get("figure_count", expect.count)) != expect.count:
        out.append(f"figure_count {verdict.get('figure_count')} != {expect.count}")
    if verdict.get("outfits_match") is False:
        out.append("outfits")
    if verdict.get("scale_ok") is False:
        out.append("scale")
    if verdict.get("human_skin") is True:
        out.append("human_skin")
    if verdict.get("cartoon_face") is True:
        out.append("cartoon_face")
    return out


class VisionChecker:
    def __init__(self, key: str, model: str = VISION_MODEL, client: httpx.Client | None = None, sleep=time.sleep):
        self._key, self._model, self._client, self._sleep, self.calls = key, model, client or httpx.Client(timeout=90), sleep, 0  # calls: approximate under threads

    def check(self, image: Path, expect: Expect) -> dict | None:
        """The verdict dict, or None when the check could not run (never raises)."""
        try:
            img = Image.open(image).convert("RGB")
            img.thumbnail((576, 1024))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=85)
            outfits = ("\n" + "\n".join(expect.outfits)) if expect.outfits else ""
            body = {"contents": [{"parts": [{"text": CHECK_PROMPT.format(count=expect.count, outfits=outfits)},
                                            {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}}]}],
                    "generationConfig": {"responseMimeType": "application/json"}}
            for wait in (5, 20, None):
                self.calls += 1
                r = self._client.post(VISION_URL.format(model=self._model), json=body, headers={"x-goog-api-key": self._key})
                if r.status_code == 429 or r.status_code >= 500:
                    if wait is None:
                        return None
                    self._sleep(wait)
                    continue
                r.raise_for_status()
                v = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                return v[0] if isinstance(v, list) and v else v
        except Exception:
            return None


# ---------- check and re-roll ----------

@dataclass
class ShotResult:
    path: Path
    seed: int
    passed: bool
    attempts: list[dict]  # {seed, failures, verdict} per try
    rerolled: bool = False
    kept: str = "first"  # "first" or "second": which try the picture is from

    def meta(self) -> dict:
        return {"path": self.path.name, "seed": self.seed, "passed": self.passed, "rerolled": self.rerolled, "kept": self.kept, "attempts": self.attempts}


REROLL_STEP = 7919


def make_checked(gen, checker, prompt: str, refs: list[Path], expect: Expect, seed: int) -> ShotResult:
    """Make a shot; if the check fails make it once more with a new seed; keep the one with fewer failures (a tie keeps the first)."""
    first = gen.generate(prompt, refs, seed)
    v1 = checker.check(first, expect)
    f1 = failures(v1, expect)
    attempts = [{"seed": seed, "failures": f1, "verdict": v1}]
    if not f1:
        return ShotResult(first, seed, True, attempts)
    seed2 = seed + REROLL_STEP
    try:
        second = gen.generate(prompt, refs, seed2)
    except ImageBudget:
        return ShotResult(first, seed, False, attempts)
    v2 = checker.check(second, expect)
    f2 = failures(v2, expect)
    attempts.append({"seed": seed2, "failures": f2, "verdict": v2})
    if len(f2) < len(f1):
        return ShotResult(second, seed2, not f2, attempts, True, "second")
    return ShotResult(first, seed, False, attempts, True, "first")
