import sys
import wave

import pytest

from autopilot.voice import KokoroVoice, wav_seconds


def test_wav_seconds_reads_duration(tmp_path):
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 48000)
    assert wav_seconds(path) == pytest.approx(2.0)


def test_kokoro_missing_gives_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "kokoro", None)
    with pytest.raises(RuntimeError, match="uv sync --extra voice"):
        KokoroVoice()


def test_empty_text_raises(tmp_path):
    pytest.importorskip("kokoro")
    with pytest.raises(ValueError):
        KokoroVoice().speak("   ", tmp_path / "out.wav")
