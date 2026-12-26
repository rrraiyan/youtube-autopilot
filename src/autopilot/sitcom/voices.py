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

from autopilot import calllog, choices, trace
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


def delivery(line: dict) -> str:
    """How to say the line: the director's note when there is one, else the script's emotion."""
    return line.get("delivery") or CUES.get(line.get("expression", ""), "")


def cued(line: dict) -> str:
    """The line with how to say it in square brackets: the director's delivery note when there is one, else the emotion."""
    cue = line.get("delivery") or CUES.get(line.get("expression", ""))
    return f"[{cue}] {line['text']}" if cue else line["text"]


def styled(style: str, arc: str | None) -> str:
    """A character's style tag with their arc for this episode added inside the same brackets."""
    if not arc:
        return style
    return f"{style[:-1]}; in this episode: {arc}]" if style.endswith("]") else f"{style} [in this episode: {arc}]"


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
        # distance from the heard start to the pause: zero anywhere inside it (listeners mark either edge of a pause)
        near = [(max(0, mid - length / 2 - frame, frame - mid - length / 2), mid) for length, mid in gaps]
        near = [(d, mid) for d, mid in near if mid > used and d <= reach / 0.02]
        if not near:
            raise VoiceError(f"no pause near {st:.1f} s, where a line was heard to start")
        used = min(near)[1]
        cuts.append(used)
    return cuts


LONG_SILENCE, KEEP_SILENCE = 30, 25  # 20 ms frames: dead air over 0.6 s inside a line is cut to 0.5 s
SHORT_LINE_MAX = 2.5  # seconds: a one- or two-word line may carry a gasp or a breath before the word


def squeeze(pcm, quiet, s0: int, s1: int, hop: int):
    """The clip from frame s0 to s1, with every silence longer than 0.6 s inside it cut down to 0.5 s.
    Acted lines (a gasp, then the word) leave dead air that slows the scene and breaks the length check."""
    import numpy as np
    keep, k = [], s0
    while k < s1:
        j = k
        while j < s1 and quiet[j] == quiet[k]:
            j += 1
        keep.append((k, j if not quiet[k] or j - k <= LONG_SILENCE else k + KEEP_SILENCE))
        k = j
    return np.concatenate([pcm[a * hop: b * hop] for a, b in keep])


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
        clip = squeeze(pcm, quiet, s0, s1, hop)
        secs, n_words = len(clip) / rate, max(1, len(text.split()))
        if not (0.1 <= secs / n_words <= 1.8 or (n_words <= 2 and secs <= SHORT_LINE_MAX)):
            raise VoiceError(f"cut looks wrong for '{text[:30]}' ({secs / n_words:.2f} s per word)")
        clips.append(clip.tobytes())
    return clips


FIRST_LINE_BY = 2.0  # seconds

LISTEN = """This recording should read only the following lines, in order, with pauses between them.
1. For each line give the time in seconds where it starts being spoken.
2. List anything spoken that is NOT part of these lines: words like "long pause", instructions or descriptions of how
   to speak, or extra words and lines. Breaths, gasps and laughs do not count. Empty list if there is nothing.
Answer as JSON only: {{"starts": [{{"line": 0, "start": 0.0}}, ...], "extra": ["<what was said>", ...]}}

{lines}"""


def heard_starts(path: Path, texts: list[str], ask) -> list[float]:
    """Where lines 2, 3, ... start, as heard by a listening model. `ask(prompt, wav_bytes)` returns its JSON answer.
    Raises VoiceError when the listener heard words that are not in the script (a tag or a direction read aloud)."""
    listing = "\n".join(f"{i}: {t}" for i, t in enumerate(texts))
    answer = json.loads(ask(LISTEN.format(lines=listing), path.read_bytes()))
    if isinstance(answer, dict):
        extra = [str(e) for e in answer.get("extra") or [] if str(e).strip()]
        if extra:
            raise VoiceError(f"spoken but not in the script: {'; '.join(extra)[:120]}")
        answer = answer.get("starts", [])
    starts = {int(a["line"]): float(a["start"]) for a in answer}
    if sorted(starts) != list(range(len(texts))):
        raise VoiceError(f"the listener answered for lines {sorted(starts)}")
    if starts[0] > FIRST_LINE_BY:  # the voice said something before the first line: a direction note was read aloud
        raise VoiceError(f"the first line starts at {starts[0]:.1f} s; something was spoken before it")
    out = [starts[i] for i in range(1, len(texts))]
    if out != sorted(out):
        raise VoiceError("the listener heard the lines out of order")
    return out


# models that can listen, best first; each has its own free allowance (gemini-3.5-flash is only another name for gemini-3.6-flash)
LISTEN_MODELS = "gemini-3.6-flash,gemini-helium,gemini-4-hydrogen,gemini-3.5-flash-lite"


LISTENS = "Listen to the recordings"


class GeminiListener:
    """A Gemini text model that listens to audio. One request per call; the free tier allows about 20 a day per model.
    `model` is one name or a comma list: when a model is busy, out of its allowance or gone, the next one is asked."""

    def __init__(self, key: str, model: str = LISTEN_MODELS, timeout: float = 300):
        self._key, self._timeout = key, timeout
        self.models = [m.strip() for m in model.split(",") if m.strip()]

    def __call__(self, prompt: str, wav: bytes) -> str:
        failed = []
        for model, after in zip(self.models, [*self.models[1:], None]):
            started, since = calllog.timed()
            try:
                answer = self._ask(model, prompt, wav)
            except VoiceError as e:
                failed.append(str(e))
                trace.ai(LISTENS, "gemini", model, started, since(), False, f"[a recording]\n{prompt}", error=str(e))
                if after:
                    trace.switch(LISTENS, f"gemini:{model}", f"gemini:{after}", trace.why(e), str(e))
                continue
            trace.ai(LISTENS, "gemini", model, started, since(), True, f"[a recording]\n{prompt}", answer)
            return answer
        raise VoiceError("; ".join(failed))

    def _ask(self, model: str, prompt: str, wav: bytes) -> str:
        import base64

        import httpx
        body = {"contents": [{"parts": [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}},
                                        {"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"}}
        try:
            r = httpx.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                           headers={"x-goog-api-key": self._key}, json=body, timeout=self._timeout)
        except httpx.HTTPError as e:  # its message may carry the request: keep only the kind of error
            raise VoiceError(f"{model} listener: HTTP request failed ({type(e).__name__})") from None
        if r.status_code != 200:
            raise VoiceError(f"{model} listener: HTTP {r.status_code}")
        try:
            return r.json()["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise VoiceError(f"{model} listener: HTTP 200 without an answer") from None


MAX_BATCH = 10  # lines per request: longer recordings (13 slow, directed lines) were cut wrongly and misheard


def batches(keys: list[str], out: Path) -> list[tuple[str, list[int], Path]]:
    """Which lines go in which request: each character's lines in order, split into even parts of at most MAX_BATCH.
    Returns (character, line numbers, recording path); a character in one part keeps the name _{key}_all.wav."""
    plan = []
    for key in dict.fromkeys(keys):
        mine = [n for n, k in enumerate(keys) if k == key]
        parts = -(-len(mine) // MAX_BATCH)
        size = -(-len(mine) // parts)
        for i in range(parts):
            name = f"_{key}_all.wav" if parts == 1 else f"_{key}_part{i + 1}.wav"
            plan.append((key, mine[i * size:(i + 1) * size], out / name))
    return plan


def voice_batched(ep: dict, cast: dict, out: Path, speak, sleep=time.sleep, pace: float = 20, listen=None) -> list[Path]:
    """One request per character: all their lines in order, each with its delivery, then cut into one WAV per line.
    `speak(key, [(text, delivery), ...], path)` records them (GeminiVoice.speak_lines).
    The free tier allows few requests a day, so an episode costs about as many requests as it has characters.
    With `listen` (a listening model) each cut goes where the line was heard to start: one more request per character,
    far more reliable than guessing from the pauses, which the voice does not make longer between lines."""
    out.mkdir(parents=True, exist_ok=True)
    lines = [ln for sc in ep["scenes"] for ln in sc["lines"]]
    keys = [character(cast, ln["who"]) for ln in lines]
    paths = {n: line_path(out, n, k, ln["text"], cast["characters"][k]["voice"]) for n, (k, ln) in enumerate(zip(keys, lines))}
    for key, mine, whole in batches(keys, out):
        if all(paths[n].exists() for n in mine):
            continue
        texts = [lines[n]["text"] for n in mine]
        if not whole.exists():  # a recording kept from an earlier run costs nothing
            speak(key, [(lines[n]["text"], delivery(lines[n])) for n in mine], whole)  # words and directions kept apart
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


class Voices:
    """The cast's voices on the first voice AI that works. When it fails or its daily allowance is used up, the next one
    speaks the rest with the same voice names. When none works, the first one's error says why, and the run waits."""

    def __init__(self, models: list[str], cast_of):
        self.models, self._cast_of = models, cast_of

    def record(self, how):
        first = None
        while True:
            model = self.models[0]
            try:
                return how(self._cast_of(model))
            except VoiceError as e:
                first = first or e
                if len(self.models) == 1:
                    raise first from None
                del self.models[0]
                trace.switch("Speak the lines", f"gemini:{model}", f"gemini:{self.models[0]}", trace.why(e), str(e))


def main(argv=None) -> int:
    from autopilot.story import load_env

    ap = argparse.ArgumentParser(prog="autopilot.sitcom.voices")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--cast", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", help="voice model; default: the cast file's tts_model")
    ap.add_argument("--batch", action="store_true", help="one request per character (fits the free daily allowance)")
    ap.add_argument("--listen-model", help="models that hear where lines start, in order (--batch; default: the dashboard's choice, then the usual ones)")
    a = ap.parse_args(argv)
    load_env()
    cast = json.loads(a.cast.read_text(encoding="utf-8"))
    ep = json.loads(a.episode.read_text(encoding="utf-8"))
    key = os.environ["GEMINI_API_KEY"]
    first = a.model or choices.picked("show.voice").partition(":")[2] or cast["tts_model"]
    models = [first] if a.model else list(dict.fromkeys([first, *(m.partition(":")[2] for m in choices.JOBS["show.voice"]["order"])]))
    listen = a.listen_model or ",".join(m.partition(":")[2] for m in choices.order("show.listen"))
    arcs = ep.get("direction", {}).get("arcs", {})  # written by autopilot.sitcom.director
    voices = Voices(models, lambda model: {k: GeminiVoice(key, model, c["voice"], styled(c["style"], arcs.get(k)))
                                           for k, c in cast["characters"].items()})
    if a.batch:
        speak_lines = lambda k, items, path: voices.record(lambda v: v[k].speak_lines(items, path))  # noqa: E731
        voice_batched(ep, cast, a.out, speak_lines, listen=GeminiListener(key, listen))
    else:
        voice_episode(ep, cast, a.out, lambda k, text, path: voices.record(lambda v: v[k].speak(text, path)), pace=20)
    return 0


if __name__ == "__main__":
    sys.exit(main())
