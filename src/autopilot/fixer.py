"""Fixer agents for 3D episodes: review, repair, re-check (up to a few rounds). No paid services.

    story3d ... --fix          # after rendering: review every shot, repair what can be repaired, render only those again

Reviewer: the free plan check and frame check (autopilot.shotcheck) plus, with a Gemini key, one look at a strip of
three frames per shot. Fixer: for a shot that looks lifeless, cut off or empty it asks the planner to redo that one shot
with the reviewer's words; for a dark frame it renders the shot again. Anything that needs the animation code
(a body that changes shape, popping at the start of a shot) is NOT attempted: it goes to issues.json for a person.
Every function takes its helpers as arguments, so the loop is tested without Blender or the network.
"""
import base64
import io
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from autopilot import shotcheck

REPLAN, RERENDER, CODE = "replan", "rerender", "code"


@dataclass
class Finding:
    shot: int  # 1-based; 0 = about the whole episode
    kind: str
    text: str
    fix: str  # REPLAN, RERENDER or CODE

    def as_dict(self) -> dict:
        return {"shot": self.shot, "kind": self.kind, "text": self.text, "fix": self.fix}


def plan_findings(shots: list[dict]) -> list[Finding]:
    out = []
    for text in shotcheck.plan_problems(shots):
        m = re.match(r"shot (\d+):", text)
        out.append(Finding(int(m.group(1)) if m else 0, "plan", text, REPLAN if m else CODE))
    return out


def frame_findings(frames_root: Path, shots: list[dict]) -> list[Finding]:
    out = []
    for st in shotcheck.frame_stats(frames_root):
        n = st["shot"]
        has_events = 1 <= n <= len(shots) and bool(shots[n - 1].get("events"))
        for kind, msg in st["flags"]:
            if kind == "dark":
                out.append(Finding(n, kind, f"shot {n}: {msg}", RERENDER))
            elif kind == "frozen":
                out.append(Finding(n, kind, f"shot {n}: {msg}; give a character real movement", REPLAN))
            elif kind == "missing":
                out.append(Finding(n, kind, f"shot {n}: {msg}", RERENDER))
            elif kind == "jump" and not has_events:  # lightning and door slams jump on purpose
                out.append(Finding(n, kind, f"shot {n}: {msg}", CODE))
    return out


VISION_PROMPT = """These are 3 frames (start, middle, end, left to right) from ONE shot of a 3D animated episode with soft clay-like characters.
Expected characters in this shot: {names}. Answer JSON only:
{{"characters_visible": <true if every expected character is clearly visible in most frames>,
"cut_off": <true if a head or the face is cut off by the frame edge, or most of the body is missing without being a deliberate close-up>,
"only_character": <true if the shot shows nothing but a body or face filling the screen, with no room, objects or second character visible>,
"shape_distortion": <true if a head, cap, arm or body visibly changes shape between frames, melts, stretches or merges in a way that looks broken>,
"notes": "<one short sentence>"}}"""


def frame_strip(folder: Path, width: int = 288) -> bytes | None:
    """First, middle and last rendered frame of a shot side by side as one JPEG (None if the shot has no frames)."""
    from PIL import Image

    files = sorted(Path(folder).glob("frame_*.png"))
    if not files:
        return None
    ims = []
    for f in (files[0], files[len(files) // 2], files[-1]):
        im = Image.open(f).convert("RGB")
        im.thumbnail((width, width * 2))
        ims.append(im)
    strip = Image.new("RGB", (sum(i.width for i in ims), max(i.height for i in ims)))
    x = 0
    for im in ims:
        strip.paste(im, (x, 0))
        x += im.width
    buf = io.BytesIO()
    strip.save(buf, "JPEG", quality=85)
    return buf.getvalue()


# free models that read pictures, tried in order: the first is often "high demand" (503), so never rely on one
VISION_MODELS = ("gemini-flash-latest", "gemini-3-flash-preview", "gemini-flash-lite-latest")


def gemini_vision(key: str, models=VISION_MODELS, client=None, sleep=None):
    """A function (jpeg bytes, prompt) -> dict | None that asks Gemini about one image; never raises.

    Busy or failing models are skipped for the next one; a model that answered well is asked first next time.
    """
    import time

    import httpx

    from autopilot.story_images import VISION_URL

    http = client or httpx.Client(timeout=90)
    order = [models] if isinstance(models, str) else list(models)
    wait = sleep or time.sleep

    def ask(jpeg: bytes, prompt: str) -> dict | None:
        body = {"contents": [{"parts": [{"text": prompt}, {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}]}],
                "generationConfig": {"responseMimeType": "application/json"}}
        for attempt in range(2):
            for model in list(order):
                try:
                    r = http.post(VISION_URL.format(model=model), json=body, headers={"x-goog-api-key": key})
                    if r.status_code == 429 or r.status_code >= 500:
                        continue
                    r.raise_for_status()
                    v = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    order.remove(model)
                    order.insert(0, model)
                    return v[0] if isinstance(v, list) and v else v
                except Exception:
                    continue
            if attempt == 0:
                wait(10)
        return None

    return ask


def vision_findings(frames_root: Path, shots: list[dict], names: dict[str, str], ask) -> list[Finding]:
    out, looked = [], 0
    for n, shot in enumerate(shots, 1):
        jpeg = frame_strip(Path(frames_root) / f"shot{n:02d}")
        if jpeg is None:
            continue
        cast = ", ".join(names.get(c.get("id"), str(c.get("id"))) for c in shot.get("characters", [])) or "one character"
        v = ask(jpeg, VISION_PROMPT.format(names=cast))
        if not isinstance(v, dict):
            continue  # no verdict is not a failure, but it is counted below
        looked += 1
        if v.get("characters_visible") is False:
            out.append(Finding(n, "vision", f"shot {n}: an expected character is not visible ({v.get('notes', '')}); use a wider framing "
                                            "and make sure everyone is at a mark in view", REPLAN))
        if v.get("cut_off") is True:
            out.append(Finding(n, "vision", f"shot {n}: the head or face is cut off by the frame; use a wider framing", REPLAN))
        if v.get("only_character") is True:
            out.append(Finding(n, "vision", f"shot {n}: only a body fills the screen; use a wider framing so the room and objects show", REPLAN))
        if v.get("shape_distortion") is True:
            out.append(Finding(n, "vision", f"shot {n}: a body part changes shape ({v.get('notes', '')})", CODE))
    have = sum(1 for n in range(1, len(shots) + 1) if (Path(frames_root) / f"shot{n:02d}").is_dir())
    if looked < have:  # a review that could not see is reported, never silently passed
        out.append(Finding(0, "vision", f"the picture review answered for only {looked} of {have} shots "
                                        "(AI busy or unavailable); the rest were not looked at", CODE))
    return out


def review(shots: list[dict], frames_root: Path, names: dict[str, str], ask=None) -> list[Finding]:
    found = plan_findings(shots) + frame_findings(frames_root, shots)
    if ask is not None:
        found += vision_findings(frames_root, shots, names, ask)
    return found


def fix_loop(shots: list[dict], frames_root: Path, names: dict[str, str], replan, render, ask=None, rounds: int = 2):
    """Review, repair, re-check. Returns (shots, log, issues).

    replan(shots, {shot_number: [problem texts]}) -> {shot_number: new shot dict} for the shots it could redo
    render(shot_numbers, shots) renders those shots again (their frame folders have been emptied first).
    issues are findings no round could fix (kept for a person); log has one entry per round.
    """
    shots, log, frames_root = list(shots), [], Path(frames_root)
    findings = review(shots, frames_root, names, ask)
    for rnd in range(1, rounds + 1):
        todo = [f for f in findings if f.fix in (REPLAN, RERENDER) and f.shot >= 1]
        if not todo:
            break
        wanted: dict[int, list[str]] = {}
        for f in todo:
            if f.fix == REPLAN:
                wanted.setdefault(f.shot, []).append(f.text)
        changed = set()
        if wanted:
            for n, new in (replan(shots, wanted) or {}).items():
                shots[n - 1] = new
                changed.add(n)
        changed |= {f.shot for f in todo if f.fix == RERENDER}
        for n in changed:
            shutil.rmtree(frames_root / f"shot{n:02d}", ignore_errors=True)
        render(sorted(changed), shots)
        after = review(shots, frames_root, names, ask)
        log.append({"round": rnd, "problems_before": [f.as_dict() for f in findings], "shots_redone": sorted(changed),
                    "problems_after": len(after)})
        findings = after
    return shots, log, [f.as_dict() for f in findings]
