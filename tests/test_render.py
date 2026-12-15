import re
import subprocess
import wave
from pathlib import Path

import pytest

from autopilot.checks import ffmpeg_exe
from autopilot.render import captions_srt, concat, render_section

TIME = r"(\d\d):(\d\d):(\d\d),(\d\d\d)"


def _cues(srt):
    cues = []
    for block in srt.strip().split("\n\n"):
        lines = block.split("\n")
        m = re.match(f"{TIME} --> {TIME}$", lines[1])
        t = [int(x) for x in m.groups()]
        start = t[0] * 3600 + t[1] * 60 + t[2] + t[3] / 1000
        end = t[4] * 3600 + t[5] * 60 + t[6] + t[7] / 1000
        cues.append((start, end, " ".join(lines[2:])))
    return cues


def test_srt_times_cover_whole_duration():
    cues = _cues(captions_srt("One short one. Two is longer than one! Three?", 10.0))
    assert len(cues) == 3
    assert cues[0][0] == 0
    assert cues[-1][1] == pytest.approx(10.0)
    assert all(a[1] == b[0] for a, b in zip(cues, cues[1:]))


def test_srt_splits_long_sentence_to_12_words():
    words = " ".join(f"w{i}" for i in range(30))
    cues = _cues(captions_srt(words + ".", 6.0))
    assert [len(c[2].split()) for c in cues] == [12, 12, 6]


def test_srt_keeps_apostrophes_colons_percent():
    text = _cues(captions_srt("It's 50%: done.", 2.0))[0][2]
    assert text == "It's 50%: done."


def test_srt_max_words_5():
    cues = _cues(captions_srt(" ".join(f"w{i}" for i in range(12)) + ".", 6.0, max_words=5))
    assert [len(c[2].split()) for c in cues] == [5, 5, 2]


@pytest.fixture
def media(tmp_path):
    audio = tmp_path / "in" / "voice.wav"
    audio.parent.mkdir()
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\x00\x00" * 48000)
    clip = audio.parent / "clip.mp4"
    subprocess.run(
        [ffmpeg_exe(), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=30:d=2",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip)],
        check=True,
    )
    return audio, clip


def _info(path: Path):
    err = subprocess.run([ffmpeg_exe(), "-i", str(path)], capture_output=True, text=True).stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err).groups()
    w, ht = re.search(r"Video:.*?, (\d{3,5})x(\d{3,5})", err).groups()
    return int(h) * 3600 + int(m) * 60 + float(s), int(w), int(ht)


def test_render_section_with_clip_matches_audio_length(tmp_path, media):
    audio, clip = media
    out = tmp_path / "out" / "s1.mp4"
    out.parent.mkdir()
    render_section(audio, clip, "Hello there. This is a test.", "Title", out)
    seconds, w, h = _info(out)
    assert seconds == pytest.approx(2.0, abs=0.2)
    assert (w, h) == (1920, 1080)


def test_render_section_without_clip_makes_card(tmp_path, media):
    audio, _ = media
    out = tmp_path / "out" / "card.mp4"
    out.parent.mkdir()
    render_section(audio, None, "Hello there.", "My Title: 50%", out)
    seconds, w, h = _info(out)
    assert seconds == pytest.approx(2.0, abs=0.2)
    assert (w, h) == (1920, 1080)


def test_narration_with_special_characters_renders(tmp_path, media):
    audio, clip = media
    out = tmp_path / "out" / "special.mp4"
    out.parent.mkdir()
    render_section(audio, clip, 'It\'s 50%: "done"\nnext', "Title", out)
    assert out.exists()


def test_render_failure_raises_with_stderr(tmp_path, media):
    audio, _ = media
    out = tmp_path / "out" / "bad.mp4"
    out.parent.mkdir()
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        render_section(audio, tmp_path / "missing.mp4", "Hi.", "T", out)


def test_concat_adds_durations(tmp_path, media):
    audio, clip = media
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    parts = []
    for name in ("a.mp4", "b.mp4"):
        render_section(audio, clip, "Hi there.", "T", out_dir / name)
        parts.append(out_dir / name)
    joined = out_dir / "all.mp4"
    concat(parts, joined)
    assert _info(joined)[0] == pytest.approx(4.0, abs=0.3)


def test_vertical_section_is_1080x1920(tmp_path, media):
    audio, clip = media
    out = tmp_path / "out" / "v.mp4"
    out.parent.mkdir()
    render_section(audio, clip, "Hi there.", "T", out, vertical=True)
    seconds, w, h = _info(out)
    assert (w, h) == (1080, 1920)
    assert seconds == pytest.approx(2.0, abs=0.2)


def test_vertical_caps_at_59_seconds(tmp_path):
    audio = tmp_path / "long.wav"
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 8000 * 61)
    out = tmp_path / "out" / "v.mp4"
    out.parent.mkdir()
    render_section(audio, None, "Hi there.", "T", out, vertical=True)
    assert _info(out)[0] == pytest.approx(59.0, abs=0.3)


def test_window_and_tile_keep_crop_and_kind():
    from pathlib import Path
    from autopilot.pipeline import _tile, _window
    from autopilot.render import Shot
    shot = Shot(1.0, 5.0, Path("a.jpg"), crop=(0.1, 0.2, 0.5, 0.5), kind="photo")
    (out,) = _tile(_window([shot], 2.0, 4.0))
    assert (out.start, out.end, out.offset, out.crop, out.kind) == (0.0, 2.0, 1.0, (0.1, 0.2, 0.5, 0.5), "photo")
