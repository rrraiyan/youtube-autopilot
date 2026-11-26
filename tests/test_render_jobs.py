import sys
import types

from autopilot import pipeline


def test_jobs_run_serially_by_default(monkeypatch):
    monkeypatch.delenv("AUTOPILOT_RENDERER", raising=False)
    seen = []
    monkeypatch.setattr(pipeline, "render_window", lambda *a, **k: seen.append((a, k)))
    pipeline.render_jobs([((1, 2), {"vertical": True}), ((3,), {})])
    assert seen == [((1, 2), {"vertical": True}), ((3,), {})]


def test_a_named_runner_takes_over(monkeypatch):
    got = []
    monkeypatch.setitem(sys.modules, "fake_runner", types.SimpleNamespace(run=got.append))
    monkeypatch.setenv("AUTOPILOT_RENDERER", "fake_runner:run")
    monkeypatch.setattr(pipeline, "render_window", lambda *a, **k: (_ for _ in ()).throw(AssertionError("serial path used")))
    pipeline.render_jobs([((1,), {})])
    assert got == [[((1,), {})]]
