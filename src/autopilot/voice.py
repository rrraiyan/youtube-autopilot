import base64
import hashlib
import os
import shutil
import time
import wave
from array import array
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

import httpx

from autopilot import usage
from autopilot.align import MIN_RATIO, Alignment, SentenceTimes, Word, align_chunk, script_words, spread_words

SAMPLE_RATE = 24000
CHUNK_WORDS = 900  # one TTS call voices whole sections up to about this many words
MIN_SENTENCE_HEARD = 0.6  # a sentence with fewer of its words heard than this counts as missing from the recording
TAIL_WORDS = 5  # the last words of a chunk must all be heard: a voice that stops early loses the end
RETRY_CAP = 30.0  # seconds: the longest a 429/5xx answer may ask us to wait before the one retry
RETRY_DEFAULT = 5.0
_sleep = time.sleep
INTERACTIONS_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_URL ="https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class Voice(Protocol):
    def speak(self, text: str, out_path: Path) -> float: ...  # writes a WAV, returns seconds


class KokoroVoice:
    def __init__(self, voice: str = "af_heart", speed: float = 1.0):
        try:
            import numpy
            import soundfile
            from kokoro import KPipeline
        except ImportError as e:
            raise RuntimeError("voice needs the voice extra: run `uv sync --extra voice`") from e
        self._numpy = numpy
        self._soundfile = soundfile
        self._voice = voice
        self._speed = speed
        self.engine, self.voice_name = "kokoro", voice
        self.name = f"{voice}@{speed}"  # part of the recording cache key: another voice or speed records anew
        self._pipeline = KPipeline(lang_code=voice[0])  # a = American English, b = British English

    def speak(self, text: str, out_path: Path) -> float:
        if not text.strip():
            raise ValueError("text is empty")
        chunks = [
            audio.detach().cpu().numpy() if hasattr(audio, "detach") else audio
            for _, _, audio in self._pipeline(text, voice=self._voice, speed=self._speed)
        ]
        if not chunks:
            raise ValueError("no audio produced")
        self._soundfile.write(
            str(out_path), self._numpy.concatenate(chunks), SAMPLE_RATE, subtype="PCM_16"
        )
        return wav_seconds(out_path)


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def join_wavs(paths: list[Path], gaps: list[float], out_path: Path) -> None:
    """Join WAV files of the same format, adding gaps[i] seconds of silence after file i."""
    params, frames = None, []
    for path, gap in zip(paths, gaps):
        with wave.open(str(path), "rb") as w:
            if params is None:
                params = w.getparams()
            elif (w.getnchannels(), w.getsampwidth(), w.getframerate()) != params[:3]:
                raise ValueError(f"{path.name} has a different audio format")
            frames.append(w.readframes(w.getnframes()))
        frames.append(b"\0" * (round(gap * params.framerate) * params.sampwidth * params.nchannels))
    with wave.open(str(out_path), "wb") as w:
        w.setparams(params)
        w.writeframes(b"".join(frames))


class VoiceError(Exception):
    pass


def _strip_wav(data: bytes) -> bytes:
    """The sound samples only. Newer Gemini voice models send a whole WAV file (a header, then a metadata chunk after the
    sound); written out as raw sound, the header clicks and the metadata crackles at the end of every line."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    pos = 12
    while pos + 8 <= len(data):
        kind, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
        if kind == b"data":
            return data[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)  # chunks are padded to an even length
    raise VoiceError("WAV answer has no sound data")


class GeminiVoice:
    """One Gemini text-to-speech model with one prebuilt voice; each speak() is one API request, or two when the first got a 429/5xx."""

    def __init__(self, key: str, model: str, voice: str = "Charon", style_tags: str = "",
                 client: httpx.Client | None = None, timeout: float = 180):  # 900 words took 40 s when measured
        self._key, self._client, self._timeout = key, client, timeout
        self.engine, self.voice_name, self.style_tags = model, voice, style_tags.strip()
        self.name = f"{model}|{voice}|{self.style_tags}"

    def speak(self, text: str, out_path: Path) -> float:
        if not text.strip():
            raise ValueError("text is empty")
        body = {
            # a style tag in square brackets is not read aloud by the tts models; a spoken prefix would be
            "contents": [{"parts": [{"text": f"{self.style_tags} {text}".strip()}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice_name}}},
            },
        }
        for attempt in (0, 1):  # a busy or failing server (429, 5xx) gets one more try after a short wait
            try:
                usage.count("voice")
                r = (self._client or httpx).post(
                    GEMINI_URL.format(model=self.engine), headers={"x-goog-api-key": self._key}, json=body, timeout=self._timeout,
                )
            except httpx.HTTPError as e:  # the message may carry the request URL: keep only the kind of error
                raise VoiceError(f"{self.engine}: request failed ({type(e).__name__})") from None
            if attempt == 0 and (r.status_code == 429 or r.status_code >= 500):
                try:
                    wait = float(r.headers.get("retry-after", RETRY_DEFAULT))
                except ValueError:
                    wait = RETRY_DEFAULT
                _sleep(max(0.0, min(wait, RETRY_CAP)))
                continue
            break
        if r.status_code != 200:
            raise VoiceError(f"{self.engine}: HTTP {r.status_code}")
        try:
            pcm = base64.b64decode(r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise VoiceError(f"{self.engine}: no audio in the answer") from None
        pcm = _strip_wav(pcm)
        if len(pcm) < SAMPLE_RATE or len(pcm) % 2:  # under half a second, or not whole 16-bit samples
            raise VoiceError(f"{self.engine}: bad audio ({len(pcm)} bytes)")
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
        return wav_seconds(out_path)

    def speak_lines(self, lines: list[tuple[str, str]], out_path: Path) -> float:
        """Several lines in one request, each with its own delivery, as Google documents for the 3.x voice models:
        the text holds only the words to speak, each line's delivery goes in its own style field, and a <long pause>
        tag sits between lines. Directions written into the text (as in speak()) were read aloud or set off ad-libs."""
        persona = self.style_tags.strip("[] ")
        content = []
        for n, (text, delivery) in enumerate(lines):
            if n:
                content.append({"type": "text", "text": "<long pause>"})
            style = "; ".join(x for x in (delivery, persona) if x)
            item = {"type": "text", "text": text}
            if style:
                item["annotations"] = [{"type": "speech_metadata", "style": style}]
            content.append(item)
        body = {"model": self.engine, "input": [{"type": "user_input", "content": content}],
                "response_format": {"type": "audio"}, "generation_config": {"speech_config": [{"voice": self.voice_name}]}}
        for attempt in (0, 1):
            try:
                usage.count("voice")
                r = (self._client or httpx).post(INTERACTIONS_URL, headers={"x-goog-api-key": self._key}, json=body,
                                                 timeout=self._timeout)
            except httpx.HTTPError as e:
                raise VoiceError(f"{self.engine}: request failed ({type(e).__name__})") from None
            if attempt == 0 and (r.status_code == 429 or r.status_code >= 500):
                _sleep(RETRY_DEFAULT)
                continue
            break
        if r.status_code != 200:
            raise VoiceError(f"{self.engine}: HTTP {r.status_code}")
        try:
            audio = [c for step in r.json()["steps"] for c in step.get("content", []) if c.get("type") == "audio"]
            pcm = _strip_wav(base64.b64decode(audio[0]["data"]))
        except (KeyError, IndexError, TypeError, ValueError):
            raise VoiceError(f"{self.engine}: no audio in the answer") from None
        if len(pcm) < SAMPLE_RATE or len(pcm) % 2:
            raise VoiceError(f"{self.engine}: bad audio ({len(pcm)} bytes)")
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SAMPLE_RATE)
            w.writeframes(pcm)
        return wav_seconds(out_path)


@dataclass
class Narration:
    """Every sentence as its own WAV, with when each word is spoken inside that file."""
    paths: list[list[Path]] = field(default_factory=list)
    lengths: list[list[float]] = field(default_factory=list)
    words: list[list[list[Word]]] = field(default_factory=list)  # per sentence; seconds from the start of its file
    engine: str = ""
    voice: str = ""
    calls: int = 0
    note: str = ""  # e.g. word times were estimated because no aligner could load
    issues: list[str] = field(default_factory=list)  # sentences the recording lacks: the caller reports each as Issue("media", ...)

    def info(self) -> dict:
        return {"engine": self.engine, "voice": self.voice, "calls": self.calls, **({"note": self.note} if self.note else {})}


def cache_key(engine: str, voice: str, style: str, text: str) -> str:
    return hashlib.sha1(f"{engine}|{voice}|{style}|{text}".encode("utf-8")).hexdigest()


def speak_cached(voice: Voice, text: str, path: Path, cache: Path | None) -> bool:
    """Speak one sentence, reusing an earlier recording of the same words by the same voice. True when it spoke anew."""
    if cache is None:
        voice.speak(text, path)
        return True
    key = hashlib.sha1(f"{type(voice).__name__}|{getattr(voice, 'name', '')}|{text}".encode("utf-8")).hexdigest()
    saved = cache / f"{key}.wav"
    if saved.exists():
        shutil.copyfile(saved, path)
        return False
    cache.mkdir(parents=True, exist_ok=True)
    voice.speak(text, path)
    shutil.copyfile(path, saved)
    return True


def voice_sentences(voice: Voice, texts: list[list[str]], work: Path, cache: Path | None) -> Narration:
    """One sentence at a time; word times are spread over each sentence by letter count."""
    out = Narration(
        engine=getattr(voice, "engine", type(voice).__name__.lower()),
        voice=getattr(voice, "voice_name", getattr(voice, "name", "")),
    )
    for n, lines in enumerate(texts):
        out.paths.append([])
        out.lengths.append([])
        out.words.append([])
        for j, line in enumerate(lines):
            path = work / f"s{n}_{j}.wav"
            out.calls += speak_cached(voice, line, path, cache)
            length = wav_seconds(path)  # the real length, not the reported one
            out.paths[-1].append(path)
            out.lengths[-1].append(length)
            out.words[-1].append(spread_words(line, 0.0, length))
    return out


def narrate(voice, texts: list[list[str]], work: Path, cache: Path | None) -> Narration:
    if hasattr(voice, "voice_script"):
        return voice.voice_script(texts, work, cache)
    return voice_sentences(voice, texts, work, cache)


def make_chunks(texts: list[list[str]], cap: int = CHUNK_WORDS) -> list[list[tuple[int, int, str]]]:
    """Whole sections together up to `cap` words; a section longer than that is cut between sentences.

    Each chunk is a list of (section, sentence, text).
    """
    units = []
    for n, lines in enumerate(texts):
        unit, count = [], 0
        for j, line in enumerate(lines):
            w = len(line.split())
            if unit and count + w > cap:
                units.append(unit)
                unit, count = [], 0
            unit.append((n, j, line))
            count += w
        if unit:
            units.append(unit)
    chunks, current, size = [], [], 0
    for unit in units:
        w = sum(len(t.split()) for _, _, t in unit)
        if current and size + w > cap:
            chunks.append(current)
            current, size = [], 0
        current += unit
        size += w
    if current:
        chunks.append(current)
    return chunks


def chunk_text(chunk: list[tuple[int, int, str]]) -> str:
    """The sentences of a chunk as one text: a blank line wherever a new section starts."""
    out, last = [], None
    for n, _, line in chunk:
        out.append(("\n\n" if n != last else " ") + line if last is not None else line)
        last = n
    return "".join(out)


def aligner_available() -> bool:
    """Load the speech-to-text model once, before any paid TTS call. True when words can be matched to the recording."""
    if os.environ.get("GROQ_API_KEY"):
        return True  # Groq does the listening; the local model is only its fallback
    try:
        from autopilot import align

        if "m" not in align._model:
            from faster_whisper import WhisperModel

            align._model["m"] = WhisperModel(align.WHISPER_MODEL, device="cpu", compute_type="int8")
        return True
    except Exception as e:
        print(f"Alignment model unavailable ({type(e).__name__}): {e}")
        return False


def estimated_alignment(path: Path, lines: list[str]) -> Alignment:
    """Word times spread by letter count over the whole recording, for when nothing can listen to it."""
    words = spread_words(" ".join(script_words(" ".join(lines))), 0.0, wav_seconds(path))
    sentences, flags, i = [], [], 0
    for line in lines:
        n = len(script_words(line))
        got = words[i : i + n]
        i += n
        sentences.append(SentenceTimes(got[0].start, got[-1].end, got) if got else SentenceTimes(0.0, 0.0, []))
        flags.append([True] * n)
    return Alignment(1.0, sentences, flags)


def missing_sentences(alignment: Alignment, lines: list[str]) -> list[int]:
    """Sentences with under 60% of their words heard, and the last sentence if the chunk's last 5 words are not all heard."""
    flags = alignment.matched
    if len(flags) != len(lines):
        return []  # an aligner that does not say which words it matched
    bad = [k for k, f in enumerate(flags) if f and sum(f) / len(f) < MIN_SENTENCE_HEARD]
    tail = [x for f in flags for x in f][-TAIL_WORDS:]
    if tail and not all(tail):
        last = max(k for k, f in enumerate(flags) if f)
        if last not in bad:
            bad.append(last)
    return sorted(bad)


def quiet_point(frames: bytes, rate: int, start: float, end: float, window: float = 0.01) -> float:
    """The time between start and end where the sound is quietest (RMS over 10 ms windows); the middle of the quietest stretch."""
    if end <= start:
        return max(0.0, (start + end) / 2)
    samples = array("h")
    samples.frombytes(frames[: len(frames) // 2 * 2])
    size = max(1, round(window * rate))
    lo, hi = max(0, round(start * rate)), min(len(samples), round(end * rate))
    energies = []
    for a in range(lo, max(lo + 1, hi - size + 1), size):
        piece = samples[a : a + size]
        if piece:
            energies.append((sum(x * x for x in piece) / len(piece), (a + len(piece) / 2) / rate))
    if not energies:
        return (start + end) / 2
    floor = min(e for e, _ in energies) * 1.05 + 1.0
    middle = (start + end) / 2
    return min((t for e, t in energies if e <= floor), key=lambda t: abs(t - middle))


class VoiceSlot:
    """The channel's voice order. Gemini models voice the script in big chunks; Kokoro is the whole-video fallback.

    One video is voiced by one engine. If a model cannot finish every chunk (any error, bad audio, or words
    heard that do not match the script) the whole script starts again with the next Gemini model, then with
    Kokoro, so one video never mixes voices.
    """

    def __init__(self, gemini: list[GeminiVoice], kokoro: Callable[[], Voice] | None,
                 align: Callable[[Path, list[str]], Alignment] = align_chunk, cap: int = CHUNK_WORDS,
                 aligner_ready: Callable[[], bool] | None = None):
        self.gemini, self._kokoro, self._align, self._cap = gemini, kokoro, align, cap
        self._ready = aligner_ready or (aligner_available if align is align_chunk else (lambda: True))
        self.name = "slot:" + ",".join(v.name for v in gemini) + ("+kokoro" if kokoro else "")
        self._spent = 0  # Gemini requests made by the current script
        self._listen = True  # False when no aligner could load: Gemini audio is kept and timed by letter count

    def voice_script(self, texts: list[list[str]], work: Path, cache: Path | None) -> Narration:
        self._spent = 0
        if self.gemini:
            self._listen = self._ready()  # before the first paid request, so a missing model cannot waste quota
            if not self._listen:
                print("WARNING: no speech-to-text model: Gemini audio is kept and word times are estimated by letter count")
            for n, v in enumerate(self.gemini):
                last_resort = n == len(self.gemini) - 1 and self._kokoro is None
                try:
                    return self._gemini_script(v, texts, work, cache, last_resort)
                except Exception as e:  # quota, server error, timeout, bad audio: the whole script goes to the next engine
                    print(f"Voice {v.engine} gave up ({type(e).__name__}: {e}); voicing the whole video again with the next engine")
        if self._kokoro is None:
            raise VoiceError("no voice engine could voice the script")
        result = voice_sentences(self._kokoro(), texts, work, cache)
        result.calls += self._spent  # the failed Gemini requests still used quota
        return result

    def _gemini_script(self, v: GeminiVoice, texts: list[list[str]], work: Path, cache: Path | None,
                       last_resort: bool = False) -> Narration:
        out = Narration(paths=[[] for _ in texts], lengths=[[] for _ in texts], words=[[] for _ in texts])
        for number, chunk in enumerate(make_chunks(texts, self._cap)):
            text, lines = chunk_text(chunk), [t for _, _, t in chunk]
            try:
                path, alignment, missing = self._voice_chunk(v, text, lines, work / f"chunk{number}.wav", cache, last_resort)
            except VoiceError as e:
                raise VoiceError(f"chunk {number + 1}: {e}") from None
            out.issues += [f"voice: this sentence is missing from the recording: {lines[k][:80]!r}" for k in missing]
            self._slice(path, alignment, chunk, work, out)
        if not self._listen:
            out.note = "word times estimated by letter count (no speech-to-text model could load)"
        out.engine, out.voice, out.calls = v.engine, v.voice_name, self._spent
        return out

    def _voice_chunk(self, v: GeminiVoice, text: str, lines: list[str], path: Path, cache: Path | None,
                     last_resort: bool = False):
        """Returns (wav, alignment, indexes of sentences still missing). Missing ones are accepted only as a last resort."""
        saved = cache / f"{cache_key(v.engine, v.voice_name, v.style_tags, text)}.wav" if cache else None
        for attempt in (0, 1):  # a recording that does not match the script is made once more, then given up
            if attempt == 0 and saved is not None and saved.exists():
                shutil.copyfile(saved, path)
            else:
                self._spent += 1
                v.speak(text, path)
            if self._listen:
                alignment = self._align(path, lines)
                missing = missing_sentences(alignment, lines)
            else:
                alignment, missing = estimated_alignment(path, lines), []
            matches = alignment.ratio >= MIN_RATIO
            if matches and (not missing or (last_resort and attempt == 1)):
                if saved is not None and not saved.exists() and not missing:
                    cache.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, saved)
                return path, alignment, missing
            if matches:
                print(f"Voice {v.engine}: {len(missing)} sentence(s) missing or cut short in the recording")
            else:
                print(f"Voice {v.engine}: the words heard match the script only {alignment.ratio:.0%}")
        raise VoiceError(f"{v.engine}: recording does not match the script")

    @staticmethod
    def _slice(path: Path, alignment: Alignment, chunk, work: Path, out: Narration) -> None:
        """Cut the chunk's recording into one WAV per sentence, each cut at the quietest moment between two sentences."""
        with wave.open(str(path), "rb") as w:
            rate, frames, width = w.getframerate(), w.readframes(w.getnframes()), w.getsampwidth() * w.getnchannels()
        total = len(frames) // width / rate
        times = alignment.sentences
        cuts = [quiet_point(frames, rate, times[k].end, times[k + 1].start) for k in range(len(times) - 1)]
        for k, ((n, j, _), t) in enumerate(zip(chunk, times)):
            lo = cuts[k - 1] if k else max(0.0, t.start - 0.1)
            hi = cuts[k] if k < len(cuts) else min(total, t.end + 0.3)
            lo, hi = min(max(0.0, lo), total), min(max(0.0, hi), total)
            if hi - lo < 0.1:
                hi = min(total, lo + 0.1)
            piece = work / f"s{n}_{j}.wav"
            with wave.open(str(piece), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(frames[round(lo * rate) * width : round(hi * rate) * width])
            out.paths[n].append(piece)
            out.lengths[n].append(wav_seconds(piece))
            out.words[n].append([Word(x.text, max(0.0, x.start - lo), max(0.0, x.end - lo)) for x in t.words])
