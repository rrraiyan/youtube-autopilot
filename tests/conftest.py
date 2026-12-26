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
def channel_defaults():
    """A run sets the channel's caption look, picture rules and backup search words once (process-wide); each test starts
    from the neutral defaults and leaves them so."""
    from autopilot import captions, pipeline
    captions.set_look("classic")
    pipeline.configure_channel(None, "")
    yield
    captions.set_look("classic")
    pipeline.configure_channel(None, "")


@pytest.fixture(autouse=True)
def no_web_music(monkeypatch, request):
    """No test searches the web for music or reads the shared library; test_music_library tests them with fakes."""
    if request.module.__name__.endswith("test_music_library"):
        return
    from autopilot import library, music
    monkeypatch.setattr(music, "web_track", lambda *a, **k: None)
    monkeypatch.setattr(library, "fetch", lambda *a, **k: None)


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


@pytest.fixture(autouse=True)
def _count_nothing_real(tmp_path_factory, monkeypatch):
    """Tests must not add to this PC's count of free requests."""
    from autopilot import usage
    monkeypatch.setattr(usage, "FOLDER", tmp_path_factory.mktemp("usage"))


@pytest.fixture(autouse=True)
def no_dashboard_log(monkeypatch):
    """Tests send nothing to a dashboard and read no choices from one; test_trace and test_choices turn their own fakes on."""
    for name in ("AUTOPILOT_LOG_REF", "AUTOPILOT_NO_CLAUDE", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(name, "x")  # so that whatever a test sets is put back
        monkeypatch.delenv(name)
    monkeypatch.setenv("AUTOPILOT_LOG", "0")
