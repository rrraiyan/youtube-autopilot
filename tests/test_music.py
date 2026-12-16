import json
import re
import subprocess
import wave

import pytest

from autopilot.checks import ffmpeg_exe
from autopilot.pipeline import make_video, mix_music, music_track
from autopilot.voice import wav_seconds
from fakes import NOPIC, FakeLLM
from test_pipeline import ANSWERS, FakeVoice, client


def _ffmpeg(*args):
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", *map(str, args)], check=True)


def _level(path, start, length):
    """mean_volume in dB of a stretch of a file."""
    err = subprocess.run(
        [ffmpeg_exe(), "-ss", str(start), "-t", str(length), "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    ).stderr
    return float(re.search(r"mean_volume: (-?[\d.]+) dB", err).group(1))


@pytest.fixture
def tones(tmp_path):
    voice = tmp_path / "voice.wav"  # 3 s of tone, then 3 s of silence
    _ffmpeg("-f", "lavfi", "-i", "sine=f=440:d=3:r=24000", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
            "-filter_complex", "[1:a]atrim=duration=3[s];[0:a][s]concat=n=2:v=0:a=1", "-ac", "1", voice)
    music = tmp_path / "music.wav"  # 1 s, deliberately louder than the voice
    _ffmpeg("-f", "lavfi", "-i", "sine=f=220:d=1:r=24000", "-af", "volume=4", music)
    return voice, music


def test_mix_keeps_length_and_voice_louder(tmp_path, tones):
    voice, music = tones
    out = tmp_path / "mixed.wav"
    mix_music(voice, music, out)
    assert wav_seconds(out) == pytest.approx(6.0, abs=0.05)
    with wave.open(str(out)) as w:
        assert (w.getframerate(), w.getnchannels()) == (24000, 1)
    assert abs(_level(out, 2, 1) - _level(voice, 2, 1)) < 1.0  # the voice is not turned down
    assert _level(out, 4, 1) < _level(voice, 2, 1) - 15  # music alone sits well below the voice


def test_music_track_deterministic_and_none_when_empty(tmp_path):
    assert music_track(tmp_path / "missing", "slug") is None
    folder = tmp_path / "music"
    folder.mkdir()
    assert music_track(folder, "slug") is None
    for name in ("b.mp3", "a.wav", "c.ogg", "notes.txt"):
        (folder / name).write_bytes(b"x")
    picks = {music_track(folder, "slug").name for _ in range(3)}
    assert len(picks) == 1 and picks <= {"a.wav", "b.mp3", "c.ogg"}
    assert {music_track(folder, f"s{i}").name for i in range(20)} == {"a.wav", "b.mp3", "c.ogg"}  # the seed spreads over tracks


def _run(tmp_path, music):
    return make_video(
        "Black holes", ["http://example.com/a"], tmp_path / "out", tmp_path / "cache", "playbook",
        FakeLLM(ANSWERS), FakeVoice(), lambda *a: None, client(), music=music,
    )


def test_render_without_music_unchanged(tmp_path):
    out_dir, issues = _run(tmp_path, None)
    assert NOPIC(issues) == []
    metadata = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
    assert "music" not in metadata and "Music:" not in metadata["description"]


def test_music_is_mixed_and_credited(tmp_path, tones):
    _, music = tones
    out_dir, issues = _run(tmp_path, music)
    assert NOPIC(issues) == []
    metadata = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["music"] == "music.wav" and metadata["description"].endswith("Music: music")
    assert (out_dir / "video.mp4").exists()


def test_broken_music_never_fails_the_run(tmp_path):
    bad = tmp_path / "bad.mp3"
    bad.write_bytes(b"not audio")
    out_dir, issues = _run(tmp_path, bad)
    assert NOPIC(issues) == []
    assert "music" not in json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
