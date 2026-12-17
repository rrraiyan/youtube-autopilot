import os
from pathlib import Path

import pytest

from autopilot import calllog, relevance

# Test temp files go on the project's drive (C: is nearly full). pytest reads this when the first tmp_path is made.
_TMP = Path(__file__).resolve().parents[1] / ".pytest-tmp"
_TMP.mkdir(exist_ok=True)
os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", str(_TMP))


@pytest.fixture(autouse=True)
def no_relevance_model(monkeypatch):
    """No test downloads or loads the picture-check model; a test that needs scores patches relevance.score."""
    monkeypatch.setattr(relevance, "_state", {"model": None})  # as after a failed load
    relevance.reset_stats()


@pytest.fixture(autouse=True)
def no_motion(monkeypatch):
    """Renders in tests use the plain zoom: no depth model is loaded. test_motion turns it on with a fake depth."""
    monkeypatch.setenv("AUTOPILOT_MOTION", "0")


@pytest.fixture(autouse=True)
def empty_call_log():
    """Each test starts with an empty model-call log (it is process-wide)."""
    calllog.LOG.clear()


@pytest.fixture(autouse=True)
def no_voice_waits(monkeypatch):
    """A failed voice chunk waits 30 s before its second try: tests do not wait."""
    from autopilot import voice
    monkeypatch.setattr(voice, "_sleep", lambda s: None)


class _Chain:
    calls = 0


@pytest.fixture
def fake_kit(monkeypatch):
    """main() and --from-package with no network: CLIP "available", model chains and the picture judge are fakes. Returns the fakes."""
    import autopilot.__main__ as cli

    fakes = {"llm": _Chain(), "writer": _Chain(), "judge": object(), "judge_made": []}
    monkeypatch.setattr(cli.relevance, "status", lambda: {"available": True})
    monkeypatch.setattr(cli, "build_models", lambda *a, **k: (fakes["llm"], fakes["writer"], []))
    monkeypatch.setattr(cli, "_make_judge", lambda *a, **k: fakes["judge_made"].append(1) or fakes["judge"])
    return fakes
