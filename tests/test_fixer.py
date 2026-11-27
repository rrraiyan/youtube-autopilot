import numpy as np
from PIL import Image

from autopilot import fixer


def write_frames(folder, moving: bool, n=8, dark=False):
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(1, n + 1):
        arr = np.full((170, 96, 3), 3 if dark else 120, dtype=np.uint8)
        if moving:
            arr[:, : 8 * i] = 8 if dark else 220  # something changes every frame
        Image.fromarray(arr).save(folder / f"frame_{i:04d}.png")


def alive(n=1, framing="wide"):
    return {"seconds": 4.0, "events": [], "characters": [{"id": "elias"}],
            "actions": [{"do": "walk_to"}], "camera": {"framing": framing, "move": "push_in"}}


def lifeless():
    return {"seconds": 4.0, "events": [], "characters": [{"id": "elias"}],
            "actions": [{"do": "idle"}], "camera": {"framing": "wide", "move": "push_in"}}


def test_frame_findings_flag_frozen_and_dark(tmp_path):
    write_frames(tmp_path / "shot01", moving=True)
    write_frames(tmp_path / "shot02", moving=False)
    write_frames(tmp_path / "shot03", moving=True, dark=True)
    found = fixer.frame_findings(tmp_path, [alive(), alive(), alive()])
    kinds = {(f.shot, f.kind, f.fix) for f in found}
    assert (2, "frozen", fixer.REPLAN) in kinds
    assert (3, "dark", fixer.RERENDER) in kinds
    assert not any(f.shot == 1 for f in found)


def test_loop_replans_only_the_bad_shot_and_rechecks(tmp_path):
    write_frames(tmp_path / "shot01", moving=True)
    write_frames(tmp_path / "shot02", moving=False)
    shots = [alive(), lifeless()]
    rendered = []

    def replan(cur, wanted):
        assert list(wanted) == [2]
        return {2: alive()}

    def render(changed, cur):
        rendered.append(changed)
        for n in changed:
            write_frames(tmp_path / f"shot{n:02d}", moving=True)

    new, log, issues = fixer.fix_loop(shots, tmp_path, {"elias": "Elias"}, replan, render, rounds=2)
    assert rendered == [[2]]  # shot 1 was not rendered again
    assert new[1]["actions"][0]["do"] == "walk_to"
    assert len(log) == 1 and log[0]["problems_after"] == 0
    assert issues == []


def test_code_problems_are_reported_not_fixed(tmp_path):
    write_frames(tmp_path / "shot01", moving=True)
    shots = [alive()]
    ask = lambda jpeg, prompt: {"characters_visible": True, "cut_off": False, "only_character": False,
                                "shape_distortion": True, "notes": "head melts"}
    called = []
    new, log, issues = fixer.fix_loop(shots, tmp_path, {"elias": "Elias"}, lambda *a: called.append(1) or {},
                                      lambda *a: called.append(2), ask, rounds=2)
    assert called == [] and log == []
    assert issues and issues[0]["fix"] == fixer.CODE and "head melts" in issues[0]["text"]


def test_blind_review_is_reported(tmp_path):
    write_frames(tmp_path / "shot01", moving=True)
    found = fixer.vision_findings(tmp_path, [alive()], {"elias": "Elias"}, lambda jpeg, prompt: None)
    assert found and "only 0 of 1" in found[0].text


def test_vision_falls_back_to_the_next_model():
    class R:
        def __init__(self, code, text=""):
            self.status_code, self._text = code, text

        def raise_for_status(self):
            pass

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": self._text}]}}]}

    class Client:
        def __init__(self):
            self.urls = []

        def post(self, url, json, headers):
            self.urls.append(url)
            return R(503) if "busy" in url else R(200, '{"cut_off": false}')

    c = Client()
    ask = fixer.gemini_vision("k", ("busy-model", "good-model"), client=c, sleep=lambda s: None)
    assert ask(b"x", "p") == {"cut_off": False} and len(c.urls) == 2
