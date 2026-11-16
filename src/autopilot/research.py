import hashlib
from html.parser import HTMLParser
from pathlib import Path

import httpx

from autopilot.models import Source

HEADERS = {"User-Agent": "autopilot-research/0.1"}
WIKI_API = "https://en.wikipedia.org/w/api.php"


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _strip_html(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return " ".join("".join(parser.parts).split())


def _cache_path(cache_dir: Path, url: str) -> Path:
    return cache_dir / f"{hashlib.sha1(url.encode()).hexdigest()}.txt"


def _cached(cache_dir: Path, url: str, load) -> str:
    path = _cache_path(cache_dir, url)
    if path.exists():
        return path.read_text(encoding="utf-8")
    text = load()
    if not text.strip():
        raise ValueError(f"empty text for {url}")
    path.write_text(text, encoding="utf-8")
    return text


def _wikipedia_titles(topic: str, client: httpx.Client) -> list[str]:
    # shortcut: Wikipedia-only search is narrow, upgrade to search-grounded lookup once a free one is confirmed
    params = {"action": "query", "list": "search", "srsearch": topic, "srlimit": 3, "format": "json"}
    r = client.get(WIKI_API, params=params, headers=HEADERS)
    r.raise_for_status()
    return [hit["title"] for hit in r.json()["query"]["search"]]


def _wikipedia_text(title: str, client: httpx.Client) -> str:
    params = {"action": "query", "prop": "extracts", "explaintext": 1, "titles": title, "format": "json"}
    r = client.get(WIKI_API, params=params, headers=HEADERS)
    r.raise_for_status()
    page = next(iter(r.json()["query"]["pages"].values()))
    return page["extract"]


def _page_text(url: str, client: httpx.Client) -> str:
    r = client.get(url, headers=HEADERS, follow_redirects=True)
    r.raise_for_status()
    return _strip_html(r.text)


def fetch_sources(topic: str, urls: list[str], cache_dir: Path, client: httpx.Client) -> list[Source]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    sources = []
    if urls:
        targets = [(url, url, lambda url=url: _page_text(url, client)) for url in urls]
    else:
        try:
            titles = _wikipedia_titles(topic, client)
        except (httpx.HTTPError, KeyError, ValueError):
            titles = []
        targets = [
            (f"https://en.wikipedia.org/wiki/{t.replace(' ', '_')}", t, lambda t=t: _wikipedia_text(t, client))
            for t in titles
        ]
    for url, title, load in targets:
        try:
            sources.append(Source(url, title, _cached(cache_dir, url, load)))
        except (httpx.HTTPError, KeyError, ValueError, StopIteration):
            continue
    if not sources:
        raise RuntimeError(f"no sources found for {topic}")
    return sources
