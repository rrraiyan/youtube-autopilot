import hashlib

import httpx
import pytest

from autopilot.models import Source
from autopilot.research import fetch_sources, passages, research_plan
from fakes import FakeLLM

API = "en.wikipedia.org"


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def wiki_handler(request):
    assert request.headers["user-agent"] == "autopilot-research/0.1"
    q = request.url.params
    if q.get("list") == "search":
        assert q["srsearch"] == "black holes"
        return httpx.Response(200, json={"query": {"search": [{"title": "Black hole"}, {"title": "Event horizon"}]}})
    title = q["titles"]
    return httpx.Response(
        200, json={"query": {"pages": {"1": {"title": title, "extract": f"Text about {title}"}}}}
    )


def test_wikipedia_search_returns_sources(tmp_path):
    out = fetch_sources("black holes", [], tmp_path, client(wiki_handler))
    assert [s.title for s in out] == ["Black hole", "Event horizon"]
    assert out[0].url == "https://en.wikipedia.org/wiki/Black_hole"
    assert out[0].text == "Text about Black hole"


def test_given_urls_are_fetched_and_tags_stripped(tmp_path):
    html = "<html><style>p{color:red}</style><script>var x=1;</script><body><p>Hello <b>world</b></p></body></html>"
    seen = []

    def handler(request):
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, text=html)

    out = fetch_sources("t", ["http://a.test/x"], tmp_path, client(handler))
    assert out[0].url == "http://a.test/x"
    assert "Hello world" in out[0].text
    assert "color" not in out[0].text and "var x" not in out[0].text and "<" not in out[0].text
    assert seen == ["autopilot-research/0.1"]


def test_cache_hit_makes_no_request(tmp_path):
    url = "http://a.test/x"
    (tmp_path / f"{hashlib.sha1(url.encode()).hexdigest()}.txt").write_text("cached text", encoding="utf-8")

    def handler(request):
        raise AssertionError("network used")

    out = fetch_sources("t", [url], tmp_path, client(handler))
    assert out[0].text == "cached text"


def test_failed_url_is_skipped(tmp_path):
    def handler(request):
        if "bad" in str(request.url):
            return httpx.Response(404)
        return httpx.Response(200, text="<p>good</p>")

    out = fetch_sources("t", ["http://bad.test/", "http://ok.test/"], tmp_path, client(handler))
    assert [s.url for s in out] == ["http://ok.test/"]


def test_no_sources_raises(tmp_path):
    with pytest.raises(RuntimeError, match="no sources found for t"):
        fetch_sources("t", ["http://bad.test/"], tmp_path, client(lambda r: httpx.Response(500)))


def test_empty_text_source_is_skipped_and_not_cached(tmp_path):
    def handler(request):
        text = "   " if "empty" in str(request.url) else "<p>good</p>"
        return httpx.Response(200, text=text)

    out = fetch_sources("t", ["http://empty.test/", "http://ok.test/"], tmp_path, client(handler))
    assert [s.url for s in out] == ["http://ok.test/"]
    assert len(list(tmp_path.glob("*.txt"))) == 1


def test_empty_cached_source_is_ignored_and_refetched(tmp_path):
    from autopilot.research import _cache_path
    (tmp_path / _cache_path(tmp_path, "http://ok.test/").name).write_text("  \n", encoding="utf-8")
    out = fetch_sources("t", ["http://ok.test/"], tmp_path, client(lambda r: httpx.Response(200, text="<p>good</p>")))
    assert [s.url for s in out] == ["http://ok.test/"] and "good" in out[0].text
    assert _cache_path(tmp_path, "http://ok.test/").read_text(encoding="utf-8").strip() == "good"


def test_plan_parses_questions():
    llm = FakeLLM(['```json\n[{"question": "Why is it dark?", "search": "dark matter"}, {"question": 5}, {"x": 1}]\n```'])
    # entries that are not question/search pairs make the whole answer unreadable
    assert research_plan("t", "playbook", llm) == []
    llm = FakeLLM(['```json\n[{"question": "Why is it dark?", "search": "dark matter"}]\n```'])
    assert research_plan("t", "playbook", llm) == [{"question": "Why is it dark?", "search": "dark matter"}]
    assert "playbook" in llm.prompts[0]


def test_plan_unreadable_gives_empty():
    for answer in ("not json", '{"question": "x"}', "[1, 2]"):
        assert research_plan("t", "p", FakeLLM([answer])) == []


def test_questions_add_wikipedia_titles_capped(tmp_path):
    searched = []

    def handler(request):
        q = request.url.params
        if q.get("list") == "search":
            searched.append((q["srsearch"], q["srlimit"]))
            n = len(searched)
            hits = [{"title": f"T{n}a"}, {"title": f"T{n}b"}, {"title": f"T{n}c"}][: int(q["srlimit"])]
            return httpx.Response(200, json={"query": {"search": hits}})
        return httpx.Response(200, json={"query": {"pages": {"1": {"extract": f"Text {q['titles']}"}}}})

    questions = [{"question": f"q{i}", "search": f"s{i}"} for i in range(10)]
    out = fetch_sources("topic", [], tmp_path, client(handler), questions)
    assert searched[0] == ("topic", "3") and searched[1] == ("s0", "1")
    assert len(out) == 8 and len({s.url for s in out}) == 8
    assert out[0].text == "Text T1a"


def test_given_urls_ignore_questions(tmp_path):
    out = fetch_sources("t", ["http://a.test/x"], tmp_path, client(lambda r: httpx.Response(200, text="<p>hi</p>")),
                        [{"question": "q", "search": "s"}])
    assert [s.url for s in out] == ["http://a.test/x"]


FILLER = "\n".join(f"Filler paragraph number {i} talks about nothing in particular at all." for i in range(40))


def test_passages_pick_relevant_paragraphs():
    text = f"Opening paragraph about nothing.\n== History ==\n{FILLER}\nThe tunnel was dug by miners using dynamite.\n{FILLER}"
    out = passages([Source("http://a", "A", text)], [{"question": "How was the tunnel dug?", "search": "tunnel"}])
    assert out.startswith("URL: http://a")
    assert "The tunnel was dug by miners using dynamite." in out
    assert "Opening paragraph" not in out and "== History ==" not in out


def test_passages_mark_gaps_and_keep_order():
    text = "Alpha tunnel here.\nUnrelated middle line.\nUnrelated again.\nOmega tunnel there."
    out = passages([Source("http://a", "A", text)], [{"question": "tunnel?", "search": "x"}])
    assert out.split("\n") == ["URL: http://a", "Alpha tunnel here.", "[...]", "Omega tunnel there."]


def test_passages_cut_long_unbroken_text_at_sentences():
    text = " ".join(f"The tunnel sentence {i} is here." for i in range(200))  # one line, like a --url page
    out = passages([Source("http://a", "A", text)], [{"question": "tunnel", "search": "x"}])
    assert all(len(line) <= 1250 for line in out.split("\n"))
    assert len(out.split("\n")) > 3


def test_passages_respect_budget():
    text = "\n".join(f"Tunnel paragraph {i} " + "word " * 40 for i in range(50))
    out = passages([Source("http://a", "A", text)], [{"question": "tunnel", "search": "x"}], budget=1000)
    assert 0 < len(out) < 1200  # the budget counts paragraph text; the URL and gap lines are extra


def test_no_questions_falls_back_to_cutoff():
    out = passages([Source("http://a", "A", "x" * 6000 + "TAILMARK")], [])
    assert out == "URL: http://a\n" + "x" * 6000


def test_get_waits_and_retries_on_429():
    from autopilot.research import get

    answers = [httpx.Response(429, headers={"Retry-After": "3"}), httpx.Response(429), httpx.Response(200, text="ok")]
    waits = []
    r = get(client(lambda request: answers.pop(0)), "https://en.wikipedia.org/w/api.php", sleep=waits.append)
    assert r.text == "ok" and waits == [3.0, 5]


def test_get_gives_up_after_the_last_wait():
    from autopilot.research import get

    with pytest.raises(httpx.HTTPStatusError):
        get(client(lambda request: httpx.Response(429)), "https://en.wikipedia.org/w/api.php", sleep=lambda s: None)


def test_contact_goes_only_to_wikimedia_hosts(monkeypatch):
    import autopilot.research as research

    monkeypatch.setattr(research, "CONTACT_AGENT", "autopilot-research/0.1 (me@example.com)")
    agents = {}
    c = client(lambda request: agents.setdefault(request.url.host, request.headers["user-agent"]) and httpx.Response(200))
    for url in ("https://en.wikipedia.org/x", "https://commons.wikimedia.org/x", "https://example.com/x"):
        research.get(c, url)
    assert "me@example.com" in agents["en.wikipedia.org"] and "me@example.com" in agents["commons.wikimedia.org"]
    assert agents["example.com"] == "autopilot-research/0.1"
