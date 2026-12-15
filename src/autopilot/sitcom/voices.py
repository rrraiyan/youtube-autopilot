"""Voice every line of an episode with each character's own Gemini voice. Lines are cached by their text and voice,
so a re-run (after a quota stop, or after one line changes) only records what is missing.

    python -m autopilot.sitcom.voices --episode out/.../episode-1-final.json --cast series/bangla-comedy/cast.json --out out/.../voices
"""
import argparse
import hashlib
import json
import os
import sys
import time
import wave
from pathlib import Path

from autopilot.voice import GeminiVoice, VoiceError, wav_seconds


def character(cast: dict, who: str) -> str:
    """The cast key for a script name: 'Mahmud sir' -> 'mahmud'."""
    w = who.strip().lower()
    for key, c in cast["characters"].items():
        if w == key or w in (a.lower() for a in c.get("aliases", [])) or w.split()[0] in (a.lower() for a in c.get("aliases", [])):
            return key
    raise KeyError(f"'{who}' is not in the cast file")


def line_path(out: Path, n: int, key: str, text: str, voice: str) -> Path:
    tag = hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()[:10]
    return out / f"{n:02d}_{key}_{tag}.wav"


def voice_episode(ep: dict, cast: dict, out: Path, speak, waits=(30, 60, 120, 300, 600), sleep=time.sleep, pace: float = 0) -> list[Path]:
    """One WAV per line, in script order. `speak(key, text, path)` records one line; busy errors wait and retry.
    `pace` seconds pass after each new recording: the free voice tier refuses lines sent back to back."""
    out.mkdir(parents=True, exist_ok=True)
    lines = [ln for sc in ep["scenes"] for ln in sc["lines"]]
    paths = []
    for n, ln in enumerate(lines):
        key = character(cast, ln["who"])
        path = line_path(out, n, key, ln["text"], cast["characters"][key]["voice"])
        for wait in (*waits, None):
            if path.exists():
                break
            try:
                speak(key, ln["text"], path)
                sleep(pace)
            except VoiceError as e:
                if wait is None:
                    raise
                print(f"line {n}: {e}; trying again in {wait} s", flush=True)
                sleep(wait)
        print(f"line {n:02d} {key:7s} {wav_seconds(path):5.2f} s", flush=True)
        paths.append(path)
    return paths


PAUSE = "\n\n[long pause]\n\n"

# the script's expression for a line, as a delivery cue in square brackets (the voice models do not read these aloud)
CUES = {"happy": "cheerful", "smug": "smug, pleased with yourself", "angry": "angry", "shocked": "shocked",
        "worried": "worried", "sad": "sad", "bored": "bored, flat", "embarrassed": "embarrassed, awkward"}


def cued(line: dict) -> str:
    cue = CUES.get(line.get("expression", ""))
    return f"[{cue}] {line['text']}" if cue else line["text"]


def best_cuts(gaps: list[tuple[int, int]], texts: list[str], quiet) -> list[int]:
    """Choose one pause per line break. The voice does not always pause longer between lines than inside them, so each
    cut should sit near where its line is expected to end (by its share of the letters) and prefer longer pauses."""
    if len(texts) < 2:
        return []
    voiced = [i for i, q in enumerate(quiet) if not q]
    first, last = voiced[0], voiced[-1]
    letters = [len(t.replace(" ", "")) for t in texts]
    total, run = sum(letters), 0
    expected = []
    for c in letters[:-1]:
        run += c
        expected.append(first + (last - first) * run / total)
    span = max(1, last - first)
    gaps = sorted(gaps, key=lambda g: g[1])
    inf = float("inf")
    # cost[j][g]: best cost with break j placed at gap g; a break costs its squared distance from where it is expected,
    # minus a bonus for a long pause
    cost = [[inf] * len(gaps) for _ in expected]
    back = [[-1] * len(gaps) for _ in expected]
    for j, e in enumerate(expected):
        for g, (length, mid) in enumerate(gaps):
            here = 40 * ((mid - e) / span) ** 2 - 0.02 * length
            if j == 0:
                cost[j][g] = here
                continue
            for h in range(g):
                if cost[j - 1][h] + here < cost[j][g]:
                    cost[j][g], back[j][g] = cost[j - 1][h] + here, h
    g = min(range(len(gaps)), key=lambda g: cost[-1][g])
    if cost[-1][g] == inf:
        raise VoiceError("no way to place the line breaks in order")
    picks = []
    for j in range(len(expected) - 1, -1, -1):
        picks.append(gaps[g][1])
        g = back[j][g]
    return picks[::-1]


def snap_cuts(gaps: list[tuple[int, int]], starts: list[float], reach: float = 1.0) -> list[int]:
    """Cut at the pause nearest to where a listener heard each line start (seconds), in order, within `reach` seconds."""
    cuts, used = [], -1
    for st in starts:
        frame = st / 0.02
        near = [(abs(mid + length / 2 - frame), mid) for length, mid in gaps
                if mid > used and abs(mid + length / 2 - frame) <= reach / 0.02]
        if not near:
            raise VoiceError(f"no pause near {st:.1f} s, where a line was heard to start")
        used = min(near)[1]
        cuts.append(used)
    return cuts


def split_on_pauses(path: Path, texts: list[str], min_gap: float = 0.3, starts: list[float] | None = None) -> list[bytes]:
    """Cut one recording of several lines into one clip per line. With `starts` (where a listener heard lines 2, 3, ...
    begin) each cut goes to the nearest pause; without, best_cuts() guesses from the line lengths.
    Raises VoiceError when the cuts do not look like the lines (a missing line, or speech cut mid-line)."""
    import numpy as np

    with wave.open(str(path)) as w:
        rate, pcm = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16)
    hop = rate // 50  # 20 ms frames
    n = len(pcm) // hop
    loud = np.sqrt(np.mean(pcm[: n * hop].astype(np.float32).reshape(n, hop) ** 2, axis=1))
    quiet = loud < max(60.0, np.percentile(loud, 95) * 0.03)
    gaps, k = [], 0
    while k < n:  # runs of quiet frames inside the speech: (length, middle frame)
        if quiet[k]:
            j = k
            while j < n and quiet[j]:
                j += 1
            if k > 0 and j < n and (j - k) * 0.02 >= min_gap:
                gaps.append((j - k, (k + j) // 2))
            k = j
        else:
            k += 1
    need = len(texts) - 1
    if len(gaps) < need:
        raise VoiceError(f"found {len(gaps)} pauses for {len(texts)} lines")
    if starts is not None and len(starts) != need:
        raise VoiceError(f"the listener placed {len(starts) + 1} lines, the script has {len(texts)}")
    bounds = [0, *(snap_cuts(gaps, starts) if starts is not None else best_cuts(gaps, texts, quiet)), n]
    clips = []
    for (a, b), text in zip(zip(bounds, bounds[1:]), texts):
        seg = np.nonzero(~quiet[a:b])[0]
        if not seg.size:
            raise VoiceError("a line came out silent")
        s0, s1 = max(a, a + seg[0] - 3), min(b, a + seg[-1] + 4)  # keep 60 to 80 ms of air at each end
        clip = pcm[s0 * hop: s1 * hop]
        per_word = len(clip) / rate / max(1, len(text.split()))
        if not 0.1 <= per_word <= 1.8:
            raise VoiceError(f"cut looks wrong for '{text[:30]}' ({per_word:.2f} s per word)")
        clips.append(clip.tobytes())
    return clips


LISTEN = """This recording reads the following lines in order, with pauses between them. For each line give the time in
seconds where it starts being spoken. Answer as JSON only: [{{"line": 0, "start": 0.0}}, ...]

{lines}"""


def heard_starts(path: Path, texts: list[str], ask) -> list[float]:
    """Where lines 2, 3, ... start, as heard by a listening model. `ask(prompt, wav_bytes)` returns its JSON answer."""
    listing = "\n".join(f"{i}: {t}" for i, t in enumerate(texts))
    answer = json.loads(ask(LISTEN.format(lines=listing), path.read_bytes()))
    starts = {int(a["line"]): float(a["start"]) for a in answer}
    if sorted(starts) != list(range(len(texts))):
        raise VoiceError(f"the listener answered for lines {sorted(starts)}")
    out = [starts[i] for i in range(1, len(texts))]
    if out != sorted(out):
        raise VoiceError("the listener heard the lines out of order")
    return out


class GeminiListener:
    """A Gemini text model that listens to audio. One request per call; the free tier allows about 20 a day per model."""

    def __init__(self, key: str, model: str = "gemini-3.5-flash", timeout: float = 300):
        self._key, self.model, self._timeout = key, model, timeout

    def __call__(self, prompt: str, wav: bytes) -> str:
        import base64

        import httpx
        body = {"contents": [{"parts": [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}},
                                        {"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"}}
        r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                       headers={"x-goog-api-key": self._key}, json=body, timeout=self._timeout)
        if r.status_code != 200:
            raise VoiceError(f"{self.model} listener: HTTP {r.status_code}")
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]


def voice_batched(ep: dict, cast: dict, out: Path, speak, sleep=time.sleep, pace: float = 20, listen=None) -> list[Path]:
    """One request per character: all their lines read in order with long pauses, then cut into one WAV per line.
    The free tier allows few requests a day, so an episode costs about as many requests as it has characters.
    With `listen` (a listening model) each cut goes where the line was heard to start: one more request per character,
    far more reliable than guessing from the pauses, which the voice does not make longer between lines."""
    out.mkdir(parents=True, exist_ok=True)
    lines = [ln for sc in ep["scenes"] for ln in sc["lines"]]
    keys = [character(cast, ln["who"]) for ln in lines]
    paths = {n: line_path(out, n, k, ln["text"], cast["characters"][k]["voice"]) for n, (k, ln) in enumerate(zip(keys, lines))}
    for key in dict.fromkeys(keys):
        mine = [n for n, k in enumerate(keys) if k == key]
        if all(paths[n].exists() for n in mine):
            continue
        whole = out / f"_{key}_all.wav"
        texts = [lines[n]["text"] for n in mine]
        if not whole.exists():  # a recording kept from an earlier run costs nothing
            speak(key, PAUSE.join(cued(lines[n]) for n in mine), whole)  # each line with its own emotion
            sleep(pace)
        starts = heard_starts(whole, texts, listen) if listen and len(texts) > 1 else None
        clips = split_on_pauses(whole, texts, starts=starts)
        with wave.open(str(whole)) as w:
            params = w.getparams()
        for n, clip in zip(mine, clips):
            with wave.open(str(paths[n]), "wb") as w:
                w.setparams(params)
                w.writeframes(clip)
        print(f"{key}: {len(mine)} lines from one request", flush=True)
    return [paths[n] for n in range(len(lines))]


def main(argv=None) -> int:
    from autopilot.story import load_env

    ap = argparse.ArgumentParser(prog="autopilot.sitcom.voices")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--cast", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", help="voice model; default: the cast file's tts_model")
    ap.add_argument("--batch", action="store_true", help="one request per character (fits the free daily allowance)")
    ap.add_argument("--listen-model", default="gemini-3.5-flash", help="model that hears where lines start (--batch)")
    a = ap.parse_args(argv)
    load_env()
    cast = json.loads(a.cast.read_text(encoding="utf-8"))
    ep = json.loads(a.episode.read_text(encoding="utf-8"))
    key = os.environ["GEMINI_API_KEY"]
    model = a.model or cast["tts_model"]
    voices = {k: GeminiVoice(key, model, c["voice"], c["style"]) for k, c in cast["characters"].items()}
    speak = lambda k, text, path: voices[k].speak(text, path)  # noqa: E731
    if a.batch:
        voice_batched(ep, cast, a.out, speak, listen=GeminiListener(key, a.listen_model))
    else:
        voice_episode(ep, cast, a.out, speak, pace=20)
    return 0


if __name__ == "__main__":
    sys.exit(main())
