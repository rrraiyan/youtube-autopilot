"""AI illustrations from Cloudflare Workers AI, FLUX.1 schnell, for general scenes only (never people or named places).

Model page: https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/ . Input: "prompt" (required,
1 to 2048 characters) and optional "steps" (max 8, default 4). Output: "image", the picture in Base64 (a JPEG).
The REST call is POST https://api.cloudflare.com/client/v4/accounts/<id>/ai/run/@cf/black-forest-labs/flux-1-schnell
with "Authorization: Bearer <token>". The REST API usually wraps the model output as {"result": {"image": ...}}; the
model page does not show that wrapper, so both shapes are accepted.
Tested against the real service on 2026-11-19 (1024x1024 JPEG). The token is never printed or put in an error.
"""
import base64
import hashlib
import io
import threading
from pathlib import Path

import httpx
from PIL import Image

URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-1-schnell"
STYLE = ", digital illustration, painterly, no text"
CREDIT_URL = "https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/"
CREDIT = "AI illustration (FLUX.1 schnell)"
TRIM = 0.07  # share of the height cut from the bottom


def path_for(prompt: str, cache_dir: Path, style: str | None = None) -> Path:
    """The cache file for a prompt; a profile's own style gets its own file (the default style keeps the old names)."""
    key = prompt if not style else f"{prompt}\n{style}"
    return cache_dir / "ai" / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()}.jpg"


def generate(prompt: str, cache_dir: Path, client: httpx.Client, account_id: str, token: str, style: str | None = None) -> Path | None:
    """The picture for a prompt, reused from the cache when present; None on any error. `style` (the profile's ai_style) replaces the default."""
    path = path_for(prompt, cache_dir, style)
    if path.exists():
        return path
    try:
        r = client.post(
            URL.format(account=account_id), json={"prompt": (prompt + (f", {style}" if style else STYLE))[:2000]},
            headers={"Authorization": f"Bearer {token}"},
        )
        r.raise_for_status()
        body = r.json()
        data = base64.b64decode((body.get("result") or body)["image"], validate=True)
        Image.open(io.BytesIO(data)).verify()  # a broken picture would fail the render later
        image = Image.open(io.BytesIO(data)).convert("RGB")
        # the model sometimes paints a made-up "(c) site.com" watermark along the bottom despite "no text": cut that strip off
        # shortcut: a fixed strip; upgrade to text detection if watermarks show up elsewhere
        image = image.crop((0, 0, image.width, round(image.height * (1 - TRIM))))
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + f".{threading.get_ident()}.part")
        image.save(part, "JPEG", quality=92)
        part.replace(path)
        return path
    except Exception:  # never let the error text (it can echo the request) reach a log
        return None
