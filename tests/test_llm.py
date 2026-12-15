import json

import httpx
import pytest

from autopilot.llm import Fallback, GeminiLLM

OK = {"candidates": [{"content": {"parts": [{"text": "hello"}]}}]}


def make(handler, waits=None):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    sleep = waits.append if waits is not None else (lambda s: None)
    return GeminiLLM("secret-key", "gem-model", client=client, sleep=sleep)


def test_returns_text():
    llm = make(lambda r: httpx.Response(200, json=OK))
    assert llm.complete("hi") == "hello"


def test_sends_key_in_header_not_url():
    seen = []

    def handler(r):
        seen.append(r)
        return httpx.Response(200, json=OK)

    make(handler).complete("hi")
    r = seen[0]
    assert r.headers["x-goog-api-key"] == "secret-key"
    assert "secret-key" not in str(r.url)
    assert str(r.url) == (
        "https://generativelanguage.googleapis.com/v1beta/models/gem-model:generateContent"
    )
    assert json.loads(r.content) == {
        "contents": [{"parts": [{"text": "hi"}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }


def test_retries_429_then_succeeds():
    responses = iter([429, 429, 200])

    def handler(r):
        code = next(responses)
        return httpx.Response(code, json=OK if code == 200 else {})

    waits = []
    assert make(handler, waits).complete("hi") == "hello"
    assert waits == [5, 20]


def test_gives_up_after_three_retries():
    waits = []
    llm = make(lambda r: httpx.Response(503), waits)
    with pytest.raises(RuntimeError, match="503"):
        llm.complete("hi")
    assert waits == [5, 20, 60]
    assert llm.calls == 4


def test_counts_calls():
    responses = iter([500, 200])
    llm = make(lambda r: httpx.Response(next(responses), json=OK))
    llm.complete("hi")
    assert llm.calls == 2


@pytest.mark.parametrize("body", [{}, {"candidates": []}, {"candidates": [{}]}, {"candidates": [{"content": {}}]},
                                  {"candidates": [{"content": {"parts": [{}]}}]}])
def test_empty_answer_raises_valueerror(body):
    llm = make(lambda r: httpx.Response(200, json=body))
    with pytest.raises(ValueError, match="Gemini returned no text"):
        llm.complete("hi")


def test_fallback_uses_backup_on_error_and_sums_calls():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    primary = GeminiLLM("k", "writer", client=client, waits=())  # no retries: one failed call
    backup = make(lambda r: httpx.Response(200, json=OK))
    llm = Fallback(primary, backup)
    assert llm.complete("hi") == "hello"  # the primary failed after one call, the backup answered
    assert (primary.calls, backup.calls, llm.calls) == (1, 1, 2)
    assert llm.complete("again") == "hello"  # the primary is not tried again
    assert (primary.calls, backup.calls, llm.calls) == (1, 2, 3)


def test_fallback_uses_primary_while_it_works():
    primary, backup = make(lambda r: httpx.Response(200, json=OK)), make(lambda r: httpx.Response(500))
    llm = Fallback(primary, backup)
    assert llm.complete("hi") == "hello" and llm.calls == 1


DAILY = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [{"violations": [
    {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}
PER_MINUTE = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [{"violations": [
    {"quotaId": "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]}]}}


def test_daily_quota_429_is_not_retried():
    waits = []
    llm = make(lambda r: httpx.Response(429, json=DAILY), waits)
    with pytest.raises(RuntimeError, match="daily quota"):
        llm.complete("hi")
    assert waits == [] and llm.calls == 1


def test_per_minute_429_is_still_retried():
    responses = iter([PER_MINUTE, PER_MINUTE, None])
    waits = []

    def handler(r):
        body = next(responses)
        return httpx.Response(429, json=body) if body else httpx.Response(200, json=OK)

    assert make(handler, waits).complete("hi") == "hello"
    assert waits == [5, 20]
