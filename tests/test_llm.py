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
    assert waits == [5, 15]


def test_gives_up_after_two_retries():
    waits = []
    llm = make(lambda r: httpx.Response(503), waits)
    with pytest.raises(RuntimeError, match="503"):
        llm.complete("hi")
    assert waits == [5, 15]
    assert llm.calls == 3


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
    assert llm.complete("again") == "hello"  # a passing failure only skips that call: the primary is asked again
    assert (primary.calls, backup.calls, llm.calls) == (2, 2, 4)


def test_fallback_leaves_out_a_primary_whose_daily_quota_is_used_up():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(429, text="GenerateRequestsPerDayPerProjectPerModel")))
    primary = GeminiLLM("k", "writer", client=client, waits=())
    backup = make(lambda r: httpx.Response(200, json=OK))
    llm = Fallback(primary, backup)
    assert llm.complete("a") == "hello" and llm.complete("b") == "hello"
    assert primary.calls == 1  # never asked again today


def test_try_each_says_daily_only_when_every_model_is_out_for_the_day():
    from autopilot.llm import TryEach

    class M:
        def __init__(self, name, err):
            self.model, self.err, self.calls = name, err, 0

        def complete(self, p):
            raise RuntimeError(self.err)

    mixed = TryEach([M("a", "status 429: the daily quota is used up"), M("b", "status 503")])
    with pytest.raises(RuntimeError) as e:
        mixed.complete("x")
    assert e.value.daily is False
    with pytest.raises(RuntimeError) as e:  # a is gone for the run; b alone failing with a 503 is not "daily" either
        mixed.complete("x")
    assert e.value.daily is False and [m.model for m in mixed.models] == ["b"]
    both = TryEach([M("a", "daily quota"), M("b", "daily quota")])
    with pytest.raises(RuntimeError) as e:
        both.complete("x")
    assert e.value.daily is True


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
    assert waits == [5, 15]


def test_try_each_sends_a_failed_call_to_the_next_model_and_drops_a_used_up_one():
    from autopilot.llm import TryEach

    class M:
        def __init__(self, name, errors):
            self.model, self.errors, self.asked = name, list(errors), 0

        def complete_images(self, prompt, jpegs):
            self.asked += 1
            e = self.errors.pop(0) if self.errors else None
            if e:
                raise RuntimeError(e)
            return self.model

    a, b = M("a", ["status 503", "status 429: the daily quota is used up"]), M("b", [])
    t = TryEach([a, b])
    assert t.complete_images("p", []) == "b"  # a 503 on a: b answers the same call
    assert t.complete_images("p", []) == "b"  # a's daily quota: a is left out
    assert t.complete_images("p", []) == "b" and a.asked == 2
    dead = TryEach([M("x", ["503"])])
    import pytest
    with pytest.raises(RuntimeError, match="every model failed"):
        dead.complete_images("p", [])


def test_a_primary_that_times_out_twice_in_a_row_is_left_out():
    from autopilot.llm import Fallback

    class Slow:
        model, calls = "slow", 0

        def complete(self, prompt):
            self.calls += 1
            raise TimeoutError("timeout after 300 s")

    class Ok:
        model, calls = "ok", 0

        def complete(self, prompt):
            return "x"

    slow = Slow()
    f = Fallback(slow, Ok())
    assert [f.complete("p") for _ in range(4)] == ["x"] * 4
    assert slow.calls == 2  # two timeouts, then it is not asked again
