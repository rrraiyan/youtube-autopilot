import os
from pathlib import Path

import pytest

from autopilot import relevance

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
def _count_nothing_real(tmp_path_factory, monkeypatch):
    """Tests must not add to this PC's count of free requests."""
    from autopilot import usage
    monkeypatch.setattr(usage, "FOLDER", tmp_path_factory.mktemp("usage"))
