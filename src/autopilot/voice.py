import wave
from pathlib import Path
from typing import Protocol

SAMPLE_RATE = 24000


class Voice(Protocol):
    def speak(self, text: str, out_path: Path) -> float: ...  # writes a WAV, returns seconds


class KokoroVoice:
    def __init__(self, voice: str = "af_heart", lang_code: str = "a"):
        try:
            import numpy
            import soundfile
            from kokoro import KPipeline
        except ImportError as e:
            raise RuntimeError("voice needs the voice extra: run `uv sync --extra voice`") from e
        self._numpy = numpy
        self._soundfile = soundfile
        self._voice = voice
        self._pipeline = KPipeline(lang_code=lang_code)

    def speak(self, text: str, out_path: Path) -> float:
        if not text.strip():
            raise ValueError("text is empty")
        chunks = [
            audio.detach().cpu().numpy() if hasattr(audio, "detach") else audio
            for _, _, audio in self._pipeline(text, voice=self._voice)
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
