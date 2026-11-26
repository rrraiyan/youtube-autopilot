import subprocess
from pathlib import Path

import pytest
from imageio_ffmpeg import get_ffmpeg_exe
from PIL import Image

from autopilot import relevance


@pytest.fixture
def fake_scores(monkeypatch):
    """Skip the real model: a picture's score is looked up from its pixel colour."""
    table = {(255, 0, 0): 0.30, (0, 255, 0): 0.10, (0, 0, 255): 0.12}
    monkeypatch.setattr(relevance, "_load", lambda: object())

    class V:
        def __init__(self, v):
            self.v = v

        def __matmul__(self, other):
            return self

        T = None

        def squeeze(self, axis):
            return self.v

    monkeypatch.setattr(relevance, "_embed_images", lambda images: V([table[relevance._open(i).getpixel((0, 0))] for i in images]))
    # the real code does `images @ text.T`; V.__matmul__ ignores the text
    monkeypatch.setattr(relevance, "_embed_text", lambda text: type("T", (), {"T": None})())


def png(colour) -> bytes:
    import io

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), colour).save(buf, "PNG")
    return buf.getvalue()


def test_everything_returns_none_when_the_model_cannot_load(monkeypatch):
    monkeypatch.setattr(relevance, "_load", lambda: None)
    assert relevance.score("a river", [png((255, 0, 0))]) is None
    assert relevance.relative("a river", png((255, 0, 0)), [png((0, 255, 0))]) is None


def test_load_failure_is_swallowed_and_remembered(monkeypatch):
    monkeypatch.setattr(relevance, "_state", {})
    monkeypatch.setattr(relevance, "MODEL", "no-such-model")
    assert relevance._load() is None
    assert relevance._state["model"] is None


def test_scores_keep_picture_order(fake_scores):
    assert relevance.score("x", [png((0, 255, 0)), png((255, 0, 0)), png((0, 0, 255))]) == [0.10, 0.30, 0.12]
    assert relevance.score("x", []) == []


def test_relative_is_score_minus_mean_of_controls(fake_scores):
    r = relevance.relative("x", png((255, 0, 0)), [png((0, 255, 0)), png((0, 0, 255))])
    assert r == pytest.approx(0.30 - 0.11)


def test_margin_maths():
    assert relevance.margin(0.25, [0.10, 0.20]) == pytest.approx(0.10)
    assert relevance.relative("x", png((1, 2, 3)), []) is None


def test_frame_of_reads_a_frame_from_a_video(tmp_path):
    video = tmp_path / "t.mp4"
    subprocess.run(
        [get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=red:s=64x48:d=2:r=10", str(video)],
        check=True,
    )
    data = relevance.frame_of(video, 1.0)
    assert data and data[:2] == b"\xff\xd8"
    import io

    r, g, b = Image.open(io.BytesIO(data)).convert("RGB").getpixel((10, 10))
    assert r > 200 and g < 60 and b < 60
    assert relevance.frame_of(tmp_path / "missing.mp4", 0) is None


def test_failed_load_warns_loudly_and_status_says_why(monkeypatch, capsys):
    monkeypatch.setattr(relevance, "_state", {})
    monkeypatch.setattr(relevance, "MODEL", "no-such-model")
    assert relevance.status()["available"] is False
    assert relevance.status()["reason"]
    assert capsys.readouterr().out.count("WARNING: picture relevance model not available") == 1


def test_status_is_available_when_the_model_loads(monkeypatch):
    monkeypatch.setattr(relevance, "_state", {"model": object()})
    assert relevance.status() == {"available": True}


def test_concurrent_first_load_creates_the_model_once(monkeypatch):
    import sys
    import threading
    import time
    import types

    calls = []

    class FakeModel:
        def eval(self):
            pass

    def create(*a, **k):
        calls.append(1)
        time.sleep(0.2)
        return FakeModel(), None, None

    fake_clip = types.SimpleNamespace(create_model_and_transforms=create, get_tokenizer=lambda m: None)
    monkeypatch.setitem(sys.modules, "open_clip", fake_clip)
    monkeypatch.setitem(sys.modules, "torch", types.ModuleType("torch"))
    monkeypatch.setattr(relevance, "_state", {})
    results = []
    threads = [threading.Thread(target=lambda: results.append(relevance._load())) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert results[0] is results[1] and results[0] is not None


def test_stats_updates_from_threads_are_not_lost():
    import threading

    relevance.reset_stats()

    def work():
        for _ in range(20000):
            relevance._count(scored=1)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert relevance.STATS["scored"] == 80000
    relevance.reset_stats()
