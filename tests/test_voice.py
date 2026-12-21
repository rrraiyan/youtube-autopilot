import os
import sys
import wave
from types import SimpleNamespace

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


def _need(name):
    """On GitHub's test run (CI is set) the voice extra is installed, so a missing module there is a failure, not a skip."""
    if os.environ.get("CI"):
        return __import__(name)
    return pytest.importorskip(name)


def test_empty_text_raises(tmp_path):
    _need("kokoro")
    with pytest.raises(ValueError):
        KokoroVoice().speak("   ", tmp_path / "out.wav")


def test_voice_name_includes_speed(monkeypatch):
    _need("numpy")
    _need("soundfile")
    made = []
    fake = SimpleNamespace(KPipeline=lambda lang_code: made.append(lang_code))  # no model is loaded
    monkeypatch.setitem(sys.modules, "kokoro", fake)
    assert KokoroVoice("bm_george", 0.9).name == "bm_george@0.9"
    assert KokoroVoice().name == "af_heart@1.0"
    assert made == ["b", "a"]
