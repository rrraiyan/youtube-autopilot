import json

import httpx
import pytest

from autopilot.engine.api import Api, run_job
from autopilot.engine.__main__ import main

TOKEN = "secret-token-123"


def make_api(handler):
    return Api("https://dash.example/", TOKEN, httpx.Client(transport=httpx.MockTransport(handler)))


def test_api_sends_bearer_and_json():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"id": 7})

    assert make_api(handler).new_video(3, "geography") == 7
    r = seen[0]
    assert r.url == "https://dash.example/api/videos"
    assert r.headers["authorization"] == f"Bearer {TOKEN}"
    assert json.loads(r.content) == {"topic_id": 3, "profile": "geography"}


def test_api_error_hides_token():
    api = make_api(lambda r: httpx.Response(401, json={}))
    with pytest.raises(RuntimeError) as e:
        api.state()
    assert str(e.value) == "dashboard API /api/state: 401"
    assert TOKEN not in str(e.value)


def test_run_job_reports_failure_and_returns_1(capsys):
    posted = []

    def handler(request):
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    def boom():
        raise ValueError("bad feed")

    assert run_job("trends", make_api(handler), boom) == 1
    assert [p["status"] for p in posted] == ["started", "failed"]
    assert posted[1]["detail"] == "ValueError: bad feed"
    assert "ValueError: bad feed" in capsys.readouterr().out
    assert run_job("trends", make_api(handler), lambda: "done") == 0
    assert posted[-1] == {"status": "ok", "detail": "done"}


def test_engine_missing_env_exits_2(monkeypatch, capsys):
    for name in ("DASHBOARD_URL", "ENGINE_TOKEN", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert main(["learn"]) == 2
    assert "DASHBOARD_URL" in capsys.readouterr().err
