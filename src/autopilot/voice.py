import wave
from pathlib import Path
from typing import Protocol

SAMPLE_RATE = 24000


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
