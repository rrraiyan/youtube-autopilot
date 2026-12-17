import hashlib
import os
import re
import time
from html.parser import HTMLParser
from pathlib import Path

import httpx

from autopilot import calllog
from autopilot.checks import parse_json
from autopilot.llm import LLM
from autopilot.models import Source

CONTACT = os.environ.get("WIKIMEDIA_CONTACT", "")  # Wikimedia asks bots to name a contact; set it in .env
PLAIN_AGENT = "autopilot-research/0.1"
CONTACT_AGENT = f"{PLAIN_AGENT} ({CONTACT})" if CONTACT else PLAIN_AGENT
MAX_WAIT = 30  # a site's Retry-After can be minutes; never wait longer than this
WAITS = (2, 5, 15)  # seconds to wait after "429 Too Many Requests" before trying again


def get(client: httpx.Client, url: str, sleep=time.sleep, **kwargs) -> httpx.Response:
    """GET that waits and retries when the site says to slow down."""
    for wait in (*WAITS, None):
        host = httpx.URL(url).host
        wiki = host.endswith(("wikipedia.org", "wikimedia.org"))  # the contact goes only to the sites that ask for it
        r = client.get(url, headers={"User-Agent": CONTACT_AGENT if wiki else PLAIN_AGENT}, **kwargs)
        if r.status_code != 429 or wait is None:
            r.raise_for_status()
            return r
        sleep(min(MAX_WAIT, float(r.headers.get("Retry-After", wait)) if r.headers.get("Retry-After", "").isdigit() else wait))
WIKI_API = "https://en.wikipedia.org/w/api.php"
SOURCE_CHARS = 6000  # per source, when there are no research questions
MAX_ARTICLES = 8
PIECE_CHARS = 1200

PLAN_PROMPT = """You plan the research for a YouTube video. Follow the channel playbook.

PLAYBOOK:
{playbook}

TOPIC: {topic}

List 6 to 10 questions a curious viewer would ask about this topic. For each, give "search": a 2 to 4 word
Wikipedia search phrase that would find the answer.
Answer with a JSON list in this shape, and nothing else:
[{{"question": "...", "search": "..."}}]
"""

STOPWORDS = frozenset(
    "the and that this with from into over under than then they them their there these those what when where which "
    "while who why how about after before because been being were was are for not but its has have had can could "
    "would should will just only also very more most much many some such each every other one two three our your you "
    "his her him she all any out off onto upon like make made makes way ways even still yet across around between "
    "through during without within against along among behind below beside beyond toward towards".split()
)


def content_words(text: str) -> set[str]:
    """Content words: lower case, 3+ letters, no filler words, plurals made singular."""
    words = set()
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) > 2 and w not in STOPWORDS:
            words.add(w)
    return words


def research_plan(topic: str, playbook: str, llm: LLM) -> list[dict]:
    """6 to 10 questions a curious viewer would ask, each with a short Wikipedia search; [] if unreadable."""
    try:
        items = parse_json(llm.complete(PLAN_PROMPT.format(playbook=playbook, topic=topic)))
        found = [
            {"question": i["question"], "search": i["search"]}
            for i in items
            if isinstance(i["question"], str) and isinstance(i["search"], str) and i["search"].strip()
        ][:10]
    except (ValueError, TypeError, KeyError):
        found = []
    if not found:
        calllog.degrade("research_plan", "the research plan gave no questions; sources are searched by the topic alone")
    return found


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
        cached = path.read_text(encoding="utf-8")
        if cached.strip():  # an empty file (from an interrupted write) is no source: fetch again
            return cached
    text = load()
    if not text.strip():
        raise ValueError(f"empty text for {url}")
    path.write_text(text, encoding="utf-8")
    return text


def _wikipedia_titles(topic: str, client: httpx.Client, limit: int = 3) -> list[str]:
    # shortcut: Wikipedia-only search is narrow, upgrade to search-grounded lookup once a free one is confirmed
    params = {"action": "query", "list": "search", "srsearch": topic, "srlimit": limit, "format": "json"}
    r = get(client, WIKI_API, params=params)
    r.raise_for_status()
    return [hit["title"] for hit in r.json()["query"]["search"]]


def _wikipedia_text(title: str, client: httpx.Client) -> str:
    params = {"action": "query", "prop": "extracts", "explaintext": 1, "titles": title, "format": "json"}
    r = get(client, WIKI_API, params=params)
    r.raise_for_status()
    page = next(iter(r.json()["query"]["pages"].values()))
    return page["extract"]


def _page_text(url: str, client: httpx.Client) -> str:
    r = get(client, url, follow_redirects=True)
    r.raise_for_status()
    return _strip_html(r.text)


def fetch_sources(
    topic: str, urls: list[str], cache_dir: Path, client: httpx.Client, questions: list[dict] = (),
) -> list[Source]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    sources = []
    if urls:
        targets = [(url, url, lambda url=url: _page_text(url, client)) for url in urls]
    else:
        titles = []
        for search, limit in [(topic, 3), *[(q["search"], 1) for q in questions]]:
            try:
                titles += [t for t in _wikipedia_titles(search, client, limit) if t not in titles]
            except (httpx.HTTPError, KeyError, ValueError):
                continue
        titles = titles[:MAX_ARTICLES]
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


def _pieces(text: str) -> list[str]:
    """Paragraphs: one per line, headings dropped, pieces over PIECE_CHARS cut at sentence ends."""
    pieces = []
    for line in text.splitlines():
        line = line.strip()
        if not line or re.fullmatch(r"=+[^=].*?=+", line):
            continue
        current = ""
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if current and len(current) + len(sentence) >= PIECE_CHARS:
                pieces.append(current)
                current = ""
            current = f"{current} {sentence}".strip()
        pieces.append(current)
    return pieces


def passages(sources: list[Source], questions: list[dict], budget: int = 24000) -> str:
    """The paragraphs that best answer each question, grouped by source, in their original order.

    A line [...] marks text left out between two passages, so a quote never crosses it.
    """
    items = [(n, i, p) for n, s in enumerate(sources) for i, p in enumerate(_pieces(s.text))]
    ranked = []  # per question: the paragraphs that share a word with it, best first
    for q in questions:
        words = content_words(q["question"])
        scored = [(len(words & content_words(item[2])), item) for item in items]
        ranked.append([item for score, item in sorted(scored, key=lambda e: -e[0]) if score > 0])
    chosen, used = set(), 0
    for turn in range(max((len(r) for r in ranked), default=0)):  # one paragraph per question in turn
        for r in ranked:
            if turn < len(r) and r[turn][:2] not in chosen and used + len(r[turn][2]) <= budget:
                chosen.add(r[turn][:2])
                used += len(r[turn][2])
    if not chosen:  # no questions, or nothing matched: the start of each source
        return "\n\n".join(f"URL: {s.url}\n{s.text[:SOURCE_CHARS]}" for s in sources)
    out = []
    for n, source in enumerate(sources):
        mine = [(i, p) for m, i, p in items if m == n and (m, i) in chosen]
        if not mine:
            continue
        lines = [f"URL: {source.url}"]
        for k, (i, p) in enumerate(mine):
            if k and i != mine[k - 1][0] + 1:
                lines.append("[...]")
            lines.append(p)
        out.append("\n".join(lines))
    return "\n\n".join(out)
