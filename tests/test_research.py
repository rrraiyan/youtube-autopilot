import hashlib

import httpx
import pytest

from autopilot.research import fetch_sources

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
