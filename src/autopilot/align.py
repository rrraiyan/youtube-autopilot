"""Forced alignment: when each script word is spoken in a recording, found by listening to the recording again.

faster-whisper writes down what it hears with a time on every word; difflib then matches those words to the
script's own words, so captions use the script's spelling and a word the voice skipped is noticed.
"""
import difflib
import os
import re
import subprocess
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from autopilot import calllog, trace

MIN_RATIO = 0.85  # below this the voice skipped, repeated or added words: the recording is not trusted
# this many words in a row that the script does not have are the voice's own invention. A whole script's ratio hides them: on 23 Dec a
# Gemini voice added 86 words (35 s) between two reels of the test run and the ratio still passed. The most an honest recording
# showed in five test runs was 5 ("10 to the negative 25" for a number).
EXTRA_WORDS = 12
WHISPER_MODEL = "base.en"
_model: dict = {}


class AlignerError(RuntimeError):
    """Nothing could listen to a recording (Groq failed and the local Whisper model cannot load). The voice is not at fault: the
    run stops with this error instead of blaming the voice and falling to another one."""


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class SentenceTimes:
    start: float
    end: float
    words: list[Word]


@dataclass
class Alignment:
    ratio: float  # 1.0 when every word heard matches the script; skipped, repeated or extra words lower it
    sentences: list[SentenceTimes]
    matched: list[list[bool]] = field(default_factory=list)  # per sentence, per word: heard in the recording (empty = unknown)
    extra: str = ""  # words spoken that the script does not have: the longest run of EXTRA_WORDS or more, "" when none


def script_words(sentence: str) -> list[str]:
    """The words of a sentence that can be spoken: a lone dash or other punctuation is not a word."""
    return [w for w in sentence.split() if _norm(w)]


def _norm(word: str) -> str:
    word = unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", word)  # case, punctuation and the commas in 1,000 do not matter


GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_MODEL = "whisper-large-v3-turbo"


def transcribe_groq(path: Path, key: str, client=None) -> list[Word]:
    """The same list from Groq's hosted Whisper. The audio is sent as 64 kbps mono mp3 (the free tier takes 25 MB)."""
    import httpx

    from autopilot.checks import ffmpeg_exe

    with tempfile.TemporaryDirectory() as tmp:
        mp3 = Path(tmp) / "chunk.mp3"
        subprocess.run([ffmpeg_exe(), "-y", "-nostdin", "-loglevel", "error", "-i", str(path), "-ac", "1", "-b:a", "64k", str(mp3)], check=True)
        client = client or httpx.Client(timeout=120)
        r = client.post(
            GROQ_URL, headers={"Authorization": f"Bearer {key}"},
            data={"model": GROQ_MODEL, "response_format": "verbose_json", "timestamp_granularities[]": "word", "language": "en"},
            files={"file": ("chunk.mp3", mp3.read_bytes(), "audio/mpeg")},
        )
    r.raise_for_status()
    return [Word(w["word"].strip(), float(w["start"]), float(w["end"])) for w in r.json().get("words") or [] if w["word"].strip()]


def transcribe(path: Path) -> list[Word]:
    """Every word heard in the recording, with start and end seconds. Groq when GROQ_API_KEY is set, else (or on any error) faster-whisper."""
    key = os.environ.get("GROQ_API_KEY")
    if key:
        for attempt in (1, 2):
            try:
                started, since = calllog.timed()
                words = transcribe_groq(path, key)
                trace.ai("Hear when each word is spoken", "groq", GROQ_MODEL, started, since(), bool(words), f"[the recording {path.name}]",
                         " ".join(w.text for w in words))
                if words:
                    return words
                break
            except Exception as e:
                trace.ai("Hear when each word is spoken", "groq", GROQ_MODEL, started, since(), False, f"[the recording {path.name}]", error=type(e).__name__)
                print(f"Groq alignment failed ({type(e).__name__}){'; trying once more' if attempt == 1 else '; using local Whisper.'}")
    if "m" not in _model:
        try:
            from faster_whisper import WhisperModel

            _model["m"] = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        except Exception as e:
            raise AlignerError(
                f"cannot find where each sentence is spoken: {'Groq failed and ' if key else 'no Groq key and '}the local Whisper model "
                f"({WHISPER_MODEL}) could not load ({type(e).__name__}: {str(e)[:150]}). This is not the voice's fault"
            ) from e
    started, since = calllog.timed()
    segments, _ = _model["m"].transcribe(str(path), word_timestamps=True, language="en", beam_size=1)
    out = [Word(w.word.strip(), float(w.start), float(w.end)) for seg in segments for w in (seg.words or []) if w.word.strip()]
    trace.ai("Hear when each word is spoken", "local", f"whisper {WHISPER_MODEL}", started, since(), bool(out), f"[the recording {path.name}]",
             " ".join(w.text for w in out))
    return out


def _match_compounds(a: list[str], b: list[str], heard: list[Word], times: list, script: tuple[int, int], said: tuple[int, int]) -> None:
    """Fill in times for words that were spoken but written differently: "super-dense" heard as "super dense", "space time" as "spacetime".

    Only the same letters in the same order count, so a word that was not said is still noticed.
    """
    i, first = script[0], said[0]
    while i < script[1]:
        spans = ((i2, j, j2) for j in range(first, said[1]) for i2 in range(i + 1, min(i + 4, script[1]) + 1)
                 for j2 in range(j + 1, min(j + 4, said[1]) + 1) if "".join(a[i:i2]) == "".join(b[j:j2]))
        found = next(spans, None)
        if found is None:
            i += 1
            continue
        i2, j, j2 = found
        start, step = heard[j].start, (heard[j2 - 1].end - heard[j].start) / (i2 - i)
        for k in range(i, i2):
            times[k] = (start + step * (k - i), start + step * (k - i + 1))
        i, first = i2, j2


def align_words(sentences: list[str], heard: list[Word]) -> Alignment:
    """Match the heard words to the script's words; sentence and word times come from the matches.

    A script word the recording never says gets a time spread between its neighbours, so every word has one.
    """
    script = [w for s in sentences for w in script_words(s)]
    a = [_norm(w) for w in script]
    heard = [h for h in heard if _norm(h.text)]
    b = [_norm(h.text) for h in heard]
    times: list[tuple[float, float] | None] = [None] * len(script)
    ratio, extra = 0.0, ""
    if script and heard:
        matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
        ratio = matcher.ratio()
        for block in matcher.get_matching_blocks():
            for k in range(block.size):
                h = heard[block.b + k]
                times[block.a + k] = (h.start, h.end)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "replace":
                _match_compounds(a, b, heard, times, (i1, i2), (j1, j2))
        added = [(j2 - j1 - (i2 - i1), j1, j2) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal"]
        most, j1, j2 = max(added, default=(0, 0, 0))
        extra = " ".join(h.text for h in heard[j1:j2]) if most >= EXTRA_WORDS else ""
    known = [i for i, t in enumerate(times) if t is not None]
    was_heard = [t is not None for t in times]
    if not known:
        return Alignment(0.0, [SentenceTimes(0.0, 0.0, [Word(w, 0.0, 0.0) for w in script_words(s)]) for s in sentences], [[False] * len(script_words(s)) for s in sentences])
    for i in range(len(times)):  # fill the gaps: evenly between the nearest matched words
        if times[i] is not None:
            continue
        before = max((k for k in known if k < i), default=None)
        after = min((k for k in known if k > i), default=None)
        if before is None:
            times[i] = (times[after][0], times[after][0])
        elif after is None:
            times[i] = (times[before][1], times[before][1])
        else:
            lo, hi = times[before][1], times[after][0]
            step = max(0.0, hi - lo) / (after - before - 1)  # the unmatched words between them share the gap
            times[i] = (lo + step * (i - before - 1), lo + step * (i - before))
    out, flags, i = [], [], 0
    for s in sentences:
        words = []
        for w in script_words(s):
            words.append(Word(w, *times[i]))
            i += 1
        flags.append(was_heard[i - len(words) : i])
        out.append(SentenceTimes(words[0].start, words[-1].end, words) if words else SentenceTimes(0.0, 0.0, []))
    return Alignment(ratio, out, flags, extra)


def align_chunk(path: Path, sentences: list[str]) -> Alignment:
    return align_words(sentences, transcribe(path))


def spread_words(text: str, start: float, end: float) -> list[Word]:
    """Word times for a sentence whose only known times are its own start and end: shared out by letter count."""
    words = text.split()
    total = sum(len(w) for w in words) or 1
    out, done = [], 0
    for w in words:
        a = start + (end - start) * done / total
        done += len(w)
        out.append(Word(w, a, start + (end - start) * done / total))
    return out
