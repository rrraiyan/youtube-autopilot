import json

import httpx
import pytest

from autopilot import calllog
from autopilot.calllog import CallLog
from autopilot.llm import Fallback, GeminiLLM
from autopilot.providers import OpenAIStyleLLM, Provider, build_models, check_models

OK = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
GOOD = {"choices": [{"message": {"content": "{}"}}]}


@pytest.fixture
def lines(monkeypatch):
    seen = []
    monkeypatch.setattr(calllog, "LOG", CallLog(say=seen.append))
    return seen


def gem(handler, model="gem-a", role="writer", **kw):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiLLM("k", model, client=client, sleep=lambda s: None, role=role, **kw)


def timeout_handler(request):
    raise httpx.ReadTimeout("slow", request=request)


def outcomes():
    return [r["outcome"] for r in calllog.LOG.records()]


def test_the_log_records_ok_429_5xx_and_http_outcomes(lines):
    replies = iter([httpx.Response(503), httpx.Response(429, text="per minute"), httpx.Response(200, json=OK)])
    assert gem(lambda r: next(replies)).complete("x") == "{}"
    assert outcomes() == ["5xx 503", "429 per-minute", "ok"]
    rec = calllog.LOG.records()
    assert [r["attempt"] for r in rec] == [1, 2, 3] and rec[0]["role"] == "writer" and rec[0]["model"] == "gem-a"
    assert lines == ["Gemini gem-a (writer): 503, retrying in 5 s", "Gemini gem-a (writer): 429 per-minute, retrying in 15 s"]


def test_daily_quota_and_other_http_errors_and_bad_replies_are_named(lines):
    with pytest.raises(RuntimeError):
        gem(lambda r: httpx.Response(429, text="requests per day exhausted")).complete("x")
    with pytest.raises(httpx.HTTPStatusError):
        gem(lambda r: httpx.Response(404)).complete("x")
    with pytest.raises(ValueError):
        gem(lambda r: httpx.Response(200, json={})).complete("x")
    assert outcomes() == ["429 daily quota", "http 404", "bad reply"]


def test_a_network_error_is_named(lines):
    def boom(request):
        raise httpx.ConnectError("no", request=request)

    with pytest.raises(httpx.ConnectError):
        gem(boom).complete("x")
    assert outcomes() == ["network: ConnectError"]


def test_a_timeout_is_not_retried_and_the_fallback_switches_and_says_so(lines):
    calls = []

    def slow(request):
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    primary, backup = gem(slow, "gem-slow"), gem(lambda r: httpx.Response(200, json=OK), "gem-b")
    llm = Fallback(primary, backup)
    assert llm.complete("x") == "{}" and llm.complete("y") == "{}"
    assert len(calls) == 2  # a timeout only skips that call: the slow model is tried again on the next one
    assert outcomes() == ["timeout", "ok", "timeout", "ok"]
    assert lines[0].startswith("Gemini gem-slow (writer): timeout after ")
    assert lines[1].startswith("writer: gem-slow failed (timeout after ") and lines[1].endswith("using gem-b for this call")


def test_a_slow_ok_call_is_announced(lines, monkeypatch):
    calllog.LOG.record("judge", "gemini", "m", 0.0, 41.2, "ok")
    assert lines == ["Gemini m (judge): answered slowly (41 s)"]


def test_the_table_and_the_summary(lines):
    calllog.LOG.record("writer", "gemini", "m", 0.0, 10.0, "ok")
    calllog.LOG.record("writer", "gemini", "m", 0.0, 30.0, "timeout")
    (row,) = calllog.LOG.summary()
    assert (row["ok"], row["failed"], row["average_seconds"], row["longest_seconds"]) == (1, 1, 20.0, 30.0)
    assert "1 ok, 1 failed, average 20.0 s, longest 30.0 s" in calllog.LOG.table()


def test_openai_style_models_time_out_and_log_too(lines):
    p = Provider("nvidia", "https://x.test/v1", "nemo", "K")
    llm = OpenAIStyleLLM(p, "k", httpx.Client(transport=httpx.MockTransport(timeout_handler)), sleep=lambda s: None)
    with pytest.raises(TimeoutError):
        llm.complete("x")
    assert outcomes() == ["timeout"] and llm.calls == 1


def test_preflight_drops_a_failing_model_and_keeps_the_chain_when_all_fail(lines):
    good = gem(lambda r: httpx.Response(200, json=OK), "good")
    bad = gem(timeout_handler, "bad")
    said = []
    cheap, writer, _ = build_models({}, [bad, good], [bad, good], preflight=True, say=said.append)
    assert writer is good and cheap is good
    assert any("Model check: bad timeout" in s for s in said) and any("Model check: good ok" in s for s in said)
    assert "preflight" in {r["role"] for r in calllog.LOG.records()} and good.calls == 0  # model checks are not counted
    # every model failing: the chain stays as built
    bad2 = gem(timeout_handler, "bad2")
    said.clear()
    cheap, _, _ = build_models({}, [bad, bad2], [bad, bad2], preflight=True, say=said.append)
    assert isinstance(cheap, Fallback) and cheap.primary is bad and any(s.startswith("Warning") for s in said)


def test_a_picture_check_sends_a_picture(lines):
    seen = []

    def handler(r):
        seen.append(json.loads(r.content)["contents"][0]["parts"])
        return httpx.Response(200, json=OK)

    from autopilot.llm import tiny_jpeg
    assert check_models([gem(handler)], say=lambda s: None, jpeg=tiny_jpeg()) == [True]
    assert "inline_data" in seen[0][1]


def test_model_calls_json_and_metadata_summary_are_written(lines, tmp_path):
    from autopilot.models import Script
    from autopilot.package import write_package

    gem(lambda r: httpx.Response(200, json=OK)).complete("x")
    script = Script(topic="t", title="t", description="d", tags=[], thumbnail_text="t", sections=[], shorts=[])
    write_package(tmp_path, script, [], [], [])
    assert json.loads((tmp_path / "model_calls.json").read_text())[0]["outcome"] == "ok"
    assert json.loads((tmp_path / "metadata.json").read_text())["models"][0]["ok"] == 1
