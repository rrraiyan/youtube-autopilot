import pytest

from autopilot import align


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def raise_for_status(self):
        if self.status >= 400:
            raise RuntimeError(f"HTTP {self.status}")

    def json(self):
        return self.payload


class FakeClient:
    def __init__(self, response):
        self.response, self.calls = response, []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return self.response


@pytest.fixture
def audio(tmp_path, monkeypatch):
    monkeypatch.setattr(align.subprocess, "run", lambda cmd, **kw: open(cmd[-1], "wb").write(b"mp3"))  # fake ffmpeg
    path = tmp_path / "a.wav"
    path.write_bytes(b"x")
    return path


def test_groq_words_are_parsed_and_the_request_asks_for_word_times(audio):
    payload = {"words": [{"word": " Hello", "start": 0.0, "end": 0.4}, {"word": "world.", "start": 0.5, "end": 0.9}]}
    client = FakeClient(FakeResponse(payload))
    words = align.transcribe_groq(audio, "k", client)
    assert [(w.text, w.start, w.end) for w in words] == [("Hello", 0.0, 0.4), ("world.", 0.5, 0.9)]
    url, kw = client.calls[0]
    assert url == align.GROQ_URL and kw["data"]["model"] == "whisper-large-v3-turbo"
    assert kw["data"]["timestamp_granularities[]"] == "word" and kw["data"]["response_format"] == "verbose_json"
    assert kw["headers"]["Authorization"] == "Bearer k"


def test_transcribe_uses_groq_when_keyed_and_falls_back_on_error(audio, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(align, "transcribe_groq", lambda p, k: [align.Word("hi", 0, 1)])
    assert align.transcribe(audio)[0].text == "hi"

    def boom(p, k):
        raise RuntimeError("down")

    class Seg:
        words = [type("W", (), {"word": " local", "start": 0.0, "end": 0.5})()]

    class Model:
        def transcribe(self, *a, **k):
            return [Seg()], None

    monkeypatch.setattr(align, "transcribe_groq", boom)
    monkeypatch.setattr(align, "_model", {"m": Model()})
    assert [w.text for w in align.transcribe(audio)] == ["local"]


def test_http_error_raises_so_the_caller_can_fall_back(audio):
    with pytest.raises(RuntimeError):
        align.transcribe_groq(audio, "k", FakeClient(FakeResponse({}, 429)))
