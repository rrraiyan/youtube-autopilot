"""AI illustrations from Cloudflare Workers AI, FLUX.1 schnell, for general scenes only (never people or named places).

Model page: https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/ . Input: "prompt" (required,
1 to 2048 characters) and optional "steps" (max 8, default 4). Output: "image", the picture in Base64 (a JPEG).
The REST call is POST https://api.cloudflare.com/client/v4/accounts/<id>/ai/run/@cf/black-forest-labs/flux-1-schnell
with "Authorization: Bearer <token>". The REST API usually wraps the model output as {"result": {"image": ...}}; the
model page does not show that wrapper, so both shapes are accepted.
Not tested against the real service: there is no account yet. The token is never printed or put in an error.
"""
import base64
import hashlib
import io
from pathlib import Path

import httpx
from PIL import Image

URL = "https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/black-forest-labs/flux-1-schnell"
STYLE = ", digital illustration, painterly, no text"
CREDIT_URL = "https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/"
CREDIT = "AI illustration (FLUX.1 schnell)"


def path_for(prompt: str, cache_dir: Path) -> Path:
    return cache_dir / "ai" / f"{hashlib.sha1(prompt.encode('utf-8')).hexdigest()}.jpg"


def generate(prompt: str, cache_dir: Path, client: httpx.Client, account_id: str, token: str) -> Path | None:
    """The picture for a prompt, reused from the cache when present; None on any error."""
    path = path_for(prompt, cache_dir)
    if path.exists():
        return path
    try:
        r = client.post(
            URL.format(account=account_id), json={"prompt": (prompt + STYLE)[:2000]},
            headers={"Authorization": f"Bearer {token}"},
        )
        r.raise_for_status()
        body = r.json()
        data = base64.b64decode((body.get("result") or body)["image"], validate=True)
        Image.open(io.BytesIO(data)).verify()  # a broken picture would fail the render later
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(data)
        part.replace(path)
        return path
    except Exception:  # never let the error text (it can echo the request) reach a log
        return None
