import wave

import pytest
from PIL import Image

from autopilot.render import Shot, _still, render_window
from test_render import _info


def test_still_zooms_and_keeps_length(tmp_path):
    assert "eval=frame" in _still(0, 1920, 1080, 3.0, 1) and "zoompan" not in _still(0, 1920, 1080, 3.0, 1)
    assert "(1+0.0800*(1-" in _still(0, 1920, 1080, 4.0, -1)  # direction -1 zooms out
    work = tmp_path / "work"
    work.mkdir()
    photo = work / "p.jpg"
    Image.new("RGB", (1600, 900), (200, 80, 40)).save(photo)
    audio = work / "a.wav"
    with wave.open(str(audio), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(b"\0\0" * 72000)
    out = work / "o.mp4"
    render_window(audio, 0, 3.0, [Shot(0, 3.0, photo)], [], "", out)
    seconds, w, h = _info(out)
    assert seconds == pytest.approx(3.0, abs=0.1) and (w, h) == (1920, 1080)
    import json
    from autopilot.render import moves_file
    assert len(json.loads(moves_file(out).read_text(encoding="utf-8"))) == 1  # the shot's camera move is saved for the checks
