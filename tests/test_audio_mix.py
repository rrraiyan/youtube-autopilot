import subprocess
import wave

import pytest

from autopilot.checks import ffmpeg_exe
from autopilot.pipeline import measure_loudness, mix_music, normalize_loudness
from autopilot.render import FADE, Shot, _fades, render_window
from test_music import _level
from test_render import _info


def _ffmpeg(*args):
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", *map(str, args)], check=True)


@pytest.mark.parametrize("volume", [0.05, 0.7])  # a quiet source and a hot one both land on the target
def test_loudness_lands_on_minus_14_lufs_and_peaks_stay_under_1_5_dbtp(tmp_path, volume):
    src, out = tmp_path / "tone.wav", tmp_path / "level.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=300:d=3:r=24000", "-f", "lavfi", "-i", "sine=f=1700:d=3:r=24000",
            "-filter_complex", f"amix=inputs=2:normalize=0,volume={volume}", "-ac", "1", src)
    normalize_loudness(src, out)
    lufs, peak = measure_loudness(out)
    assert lufs == pytest.approx(-14, abs=1.0)
    assert peak <= -1.5
    with wave.open(str(out)) as w:
        assert w.getframerate() == 48000


def test_music_ducks_under_the_voice(tmp_path):
    voice, music, out = tmp_path / "v.wav", tmp_path / "m.wav", tmp_path / "o.wav"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=3000:d=6:r=24000", "-af", "volume=0.5", tmp_path / "tone.wav")
    _ffmpeg("-i", tmp_path / "tone.wav", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
            "-filter_complex", "[1:a]atrim=duration=6[s];[0:a][s]concat=n=2:v=0:a=1", "-ac", "1", voice)  # 6 s of voice, then 6 s of silence
    _ffmpeg("-f", "lavfi", "-i", "sine=f=220:d=12:r=24000", music)
    mix_music(voice, music, out)
    # music alone in the pause, unducked, would sit this far below the voice's mean level; ducking must make it quieter while the voice speaks
    unducked = _level(out, 7.5, 1)
    assert unducked > -70  # the music is there in the pause
    assert _level(out, 3, 2) > unducked + 10  # and the voice is well above it
    # the music under the voice is lower than the music in the pause: compare its 220 Hz share via a band-pass
    def band(start):
        return subprocess.run([ffmpeg_exe(), "-ss", str(start), "-t", "1.5", "-i", str(out), "-af", "bandpass=f=220:width_type=h:w=40,bandpass=f=220:width_type=h:w=40,volumedetect", "-f", "null", "-"],
                              capture_output=True, text=True).stderr.split("mean_volume:")[1].split("dB")[0]
    assert float(band(3)) < float(band(7.5)) - 5  # (the music fades out from 9 s)


def test_every_fourth_cut_cross_fades_in_the_long_video_only():
    shots = [Shot(i * 3.0, i * 3.0 + 3.0, None) for i in range(9)]
    assert _fades(shots, False) == {3, 7}
    assert _fades(shots * 2, False) == {3, 7, 11, 15}
    assert _fades(shots, True) == set()


def test_cross_fades_keep_the_exact_length(tmp_path):
    work = tmp_path / "w"
    work.mkdir()
    audio = work / "a.wav"
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\0\0" * 24000 * 12)
    shots = [Shot(i * 2.0, i * 2.0 + 2.0, None) for i in range(6)]
    assert _fades(shots, False) == {3}
    out = work / "o.mp4"
    render_window(audio, 0, 12.0, shots, [], "", out)
    seconds, w, h = _info(out)
    assert seconds == pytest.approx(12.0, abs=0.1) and (w, h) == (1920, 1080) and FADE < 2.0
