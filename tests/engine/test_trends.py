from datetime import date

import httpx
import pytest

from autopilot.engine.trends import Trend, google_trends, match, propose, scan, wikipedia_top
from fakes import FakeLLM

RSS = """<?xml version="1.0"?><rss xmlns:ht="https://trends.google.com/trending/rss"><channel>
<item><title>Warsaw uprising</title><ht:approx_traffic>2,000+</ht:approx_traffic></item>
<item><title>Big war</title><ht:approx_traffic>200+</ht:approx_traffic></item>
</channel></rss>"""

WIKI = {"items": [{"articles": [
    {"article": "Main_Page", "views": 9000000},
    {"article": "Special:Search", "views": 800000},
    {"article": "Talk:Foo", "views": 5},
    {"article": "Mount_Everest", "views": 70000},
]}]}


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parse_google_rss_traffic():
    found = google_trends(client(lambda r: httpx.Response(200, text=RSS)))
    assert found == [Trend("Warsaw uprising", "google", 2000), Trend("Big war", "google", 200)]


def test_wikipedia_skips_special_pages():
    found = wikipedia_top(client(lambda r: httpx.Response(200, json=WIKI)), date(2026, 11, 16))
    assert found == [Trend("Mount Everest", "wikipedia", 70000)]


def test_wikipedia_404_falls_back_one_day():
    urls = []

    def handler(request):
        urls.append(str(request.url))
        return httpx.Response(404 if len(urls) == 1 else 200, json=WIKI)

    wikipedia_top(client(handler), date(2026, 11, 16))
    assert urls[0].endswith("2026/11/16") and urls[1].endswith("2026/11/15")


def test_match_whole_words_case_insensitive():
    trends = [Trend("Warsaw", "google", 9), Trend("The WAR ends", "google", 5), Trend("the war ends", "wikipedia", 3)]
    assert match(trends, ["war"]) == [Trend("The WAR ends", "google", 5)]


def test_empty_keywords_takes_top_by_traffic():
    trends = [Trend(f"t{n}", "google", n) for n in range(30)]
    found = match(trends, [])
    assert len(found) == 20 and found[0].title == "t29"


class FakeApi:
    def __init__(self, keywords="war"):
        self.settings = {"active_profile": "geography", "keywords:geography": keywords, "learned_notes": ""}
        self.added = []

    def state(self):
        return {"settings": self.settings}

    def add_topics(self, topics):
        self.added += topics
        return len(topics)


def feeds(google=True, wiki=True):
    def handler(request):
        if "trends.google.com" in str(request.url):
            return httpx.Response(200, text=RSS) if google else httpx.Response(500)
        return httpx.Response(200, json=WIKI) if wiki else httpx.Response(500)
    return client(handler)


def test_one_feed_down_other_continues():
    llm = FakeLLM(['[{"title": "War video", "detail": "fits", "score": 0.5, "trend": "Big war"}]'])
    detail = scan(FakeApi(), llm, feeds(wiki=False), {}, date(2026, 11, 17))
    assert "wikipedia failed: HTTPStatusError" in detail and "1 topics added" in detail


def test_both_feeds_down_raises():
    with pytest.raises(RuntimeError):
        scan(FakeApi(), FakeLLM([]), feeds(False, False), {}, date(2026, 11, 17))


def test_no_match_makes_no_ai_call():
    llm = FakeLLM([])
    detail = scan(FakeApi("volcano"), llm, feeds(), {}, date(2026, 11, 17))
    assert llm.calls == 0 and "none matched" in detail


def test_scan_posts_at_most_5_trend_topics():
    items = ",".join(f'{{"title": "T{n}", "detail": "d", "score": {n / 10}, "trend": "Big war"}}' for n in range(8))
    api = FakeApi("")
    scan(api, FakeLLM([f"```json\n[{items}]\n```"]), feeds(), {"WIKIMEDIA_CONTACT": "me@example.com"}, date(2026, 11, 17))
    assert len(api.added) == 5
    assert {t["source"] for t in api.added} == {"trend"} and api.added[0]["profile"] == "geography"
    assert api.added[0]["title"] == "T7" and "Trend: Big war (google)" in api.added[0]["detail"]


def test_propose_unparseable_raises():
    with pytest.raises(ValueError):
        propose([Trend("x", "google", 1)], "p", "", FakeLLM(["not json"]))
