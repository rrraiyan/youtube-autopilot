import json

import httpx
import pytest

from autopilot.providers import OpenAIStyleLLM, Provider, _json_text, build_models, chain, known_providers


class Fixed:
    def __init__(self, reply=None, fail=False):
        self.reply, self.fail, self.calls = reply, fail, 0

    def complete(self, prompt):
        self.calls += 1
        if self.fail:
            raise RuntimeError("quota")
        return self.reply


def _llm(handler, **kw):
    p = Provider("nvidia", "https://x.test/v1", "nvidia/nemotron", "NVIDIA_API_KEY", {"chat_template_kwargs": {"enable_thinking": False}})
    return OpenAIStyleLLM(p, "k", httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None, **kw)


def test_a_reply_is_read_with_thinking_and_fences_removed_and_the_request_is_openai_style():
    seen = {}

    def handler(request):
        seen["url"], seen["body"], seen["auth"] = str(request.url), json.loads(request.content), request.headers["authorization"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "<think>hmm</think>\n```json\n{\"ok\": true}\n```"}}]})

    assert json.loads(_llm(handler).complete("hi")) == {"ok": True}
    assert seen["url"] == "https://x.test/v1/chat/completions" and seen["auth"] == "Bearer k"
    assert seen["body"]["model"] == "nvidia/nemotron" and seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}


def test_a_busy_server_is_retried_and_a_used_up_daily_quota_is_not():
    replies = [httpx.Response(429, text="rate limit per minute"), httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})]
    llm = _llm(lambda r: replies.pop(0))
    assert llm.complete("x") == "{}" and llm.calls == 2
    daily = _llm(lambda r: httpx.Response(429, text="requests per day exhausted"))
    with pytest.raises(RuntimeError, match="daily quota"):
        daily.complete("x")
    assert daily.calls == 1


def test_a_reply_that_is_not_json_fails_so_the_chain_moves_on():
    bad = _llm(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "Sure! Here you go."}}]}))
    backup = Fixed('{"b": 1}')
    assert chain(bad, backup).complete("x") == '{"b": 1}'


def test_json_text_keeps_a_plain_answer():
    assert _json_text('{"a": [1]}') == '{"a": [1]}'
    assert _json_text('Answer: {"a": 1}') == '{"a": 1}'


def test_a_chain_skips_a_failed_model_for_the_rest_of_the_run():
    first, second, third = Fixed(fail=True), Fixed(fail=True), Fixed("{}")
    c = chain(first, None, second, third)
    assert c.complete("a") == "{}" and c.complete("b") == "{}"
    assert (first.calls, second.calls, third.calls) == (2, 2, 2) and c.calls == 6  # every call starts at the best model again


def test_only_providers_with_keys_are_used_and_the_model_is_a_setting():
    assert known_providers({}) == []
    names = [p.name for p in known_providers({"NVIDIA_API_KEY": "a", "NVIDIA_MODEL": "nvidia/nemotron-4-super", "GROQ_API_KEY": "b",
                                               "ALT_LLM_BASE_URL": "http://localhost:8000/v1/", "ALT_LLM_MODEL": "m"})]
    assert names == ["nvidia", "groq", "alt"]
    nvidia = known_providers({"NVIDIA_API_KEY": "a", "NVIDIA_MODEL": "nvidia/nemotron-4-super"})[0]
    assert nvidia.model == "nvidia/nemotron-4-super"


def test_nemotron_checks_first_when_its_key_is_set_and_gemini_writes():
    gem_cheap, gem_writer = Fixed('{"g": "cheap"}'), Fixed('{"g": "writer"}')
    cheap, writer, names = build_models({}, gem_cheap, gem_writer)
    assert names == [] and cheap.complete("x") == '{"g": "cheap"}' and writer.complete("x") == '{"g": "writer"}'

    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"n": 1}'}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    cheap, writer, names = build_models({"NVIDIA_API_KEY": "a", "GROQ_API_KEY": "b"}, gem_cheap, gem_writer, client)
    assert names == ["nvidia", "groq"]
    assert cheap.complete("x") == '{"n": 1}'  # Nemotron answers the cheap calls
    assert writer.complete("x") == '{"g": "writer"}'  # Gemini still writes
    cheap, _, _ = build_models({"NVIDIA_API_KEY": "a", "LLM_CHECKER": "gemini"}, gem_cheap, gem_writer, client)
    assert cheap.complete("x") == '{"g": "cheap"}'


def test_the_model_check_gives_writers_more_time_and_asks_a_busy_model_twice(monkeypatch):
    import autopilot.providers as pv
    monkeypatch.setattr(pv, "BUSY_RETRY", 0)

    class M:
        def __init__(self, role, answers):
            self.role, self.answers, self.limits, self.model = role, list(answers), [], role

        def ping(self, limit, jpeg=None):
            self.limits.append(limit)
            a = self.answers.pop(0)
            if a:
                raise RuntimeError(a)

    busy, writer, dead = M("checks", ["Gemini request failed with status 503", None]), M("writer", [None]), M("x", ["status 503", "status 503"])
    lines = []
    assert pv.check_models([busy, writer, dead], lines.append) == [True, True, False]
    assert writer.limits == [pv.WRITER_PREFLIGHT] and busy.limits == [pv.PREFLIGHT_TIMEOUT] * 2
    assert "second try" in lines[0] and "also on a second try" in lines[2]


def test_openrouter_defaults_to_glm_free_with_nemotron_behind_it_and_comes_before_groq():
    from autopilot.providers import known_providers
    names = [(p.name, p.model) for p in known_providers({"OPENROUTER_API_KEY": "k", "GROQ_API_KEY": "g"})]
    assert names == [("openrouter", "z-ai/glm-5.3:free"), ("groq", "openai/gpt-oss-120b")]
    p = known_providers({"OPENROUTER_API_KEY": "k"})[0]
    assert p.timeout == 300 and p.preflight == 60
    assert p.extra == {"models": ["z-ai/glm-5.3:free", "nvidia/nemotron-3-ultra-550b-a55b:free"]}
    own = known_providers({"OPENROUTER_API_KEY": "k", "OPENROUTER_MODEL": "x/y"})[0]
    assert own.model == "x/y" and own.extra == {}  # a model the owner names is the only one asked


def test_openrouter_vision_sends_pictures_and_waits_longer_on_the_check():
    import json as _json
    import httpx
    from autopilot.providers import openrouter_vision
    sent = []

    def handler(request):
        sent.append((_json.loads(request.content), request.extensions.get("timeout")))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    m = openrouter_vision({"OPENROUTER_API_KEY": "k"})
    assert m.model == "nvidia/nemotron-3.5-super-vl:free" and openrouter_vision({}) is None
    m._client = httpx.Client(transport=httpx.MockTransport(handler))
    m.ping(20, b"\xff\xd8jpeg")
    assert m.complete_images("judge these", [b"a", b"b"]) == '{"ok": true}'
    ping, (body, _) = sent[0], sent[1]
    content = body["messages"][0]["content"]
    assert [c["type"] for c in content] == ["text", "image_url", "image_url"]
    assert content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert ping[1]["read"] == 60  # the provider's 60 s, not the usual 20 s


def test_an_openrouter_per_day_429_counts_as_the_daily_quota():
    import httpx
    from autopilot.llm import _daily_quota_used_up
    r = httpx.Response(429, json={"error": {"message": "Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day"}})
    assert _daily_quota_used_up(r)


def test_llm_writer_puts_a_provider_before_the_gemini_writers():
    from autopilot.providers import build_models

    class G:
        def __init__(self, n): self.model = n

    _, writer, _ = build_models({"OPENROUTER_API_KEY": "k", "LLM_WRITER": "openrouter"}, [G("lite")], [G("flash")])
    first = writer
    while hasattr(first, "primary"):
        first = first.primary
    assert first.model == "z-ai/glm-5.3:free"


def test_a_model_check_that_hit_a_network_error_is_asked_again(monkeypatch):
    import autopilot.providers as pv
    monkeypatch.setattr(pv, "BUSY_RETRY", 0)

    class M:
        role, model = "judge", "m"

        def __init__(self):
            self.n = 0

        def ping(self, limit, jpeg=None):
            self.n += 1
            if self.n == 1:
                raise OSError("[Errno 11001] getaddrinfo failed")

    m = M()
    assert pv.check_models([m], lambda _: None) == [True] and m.n == 2
