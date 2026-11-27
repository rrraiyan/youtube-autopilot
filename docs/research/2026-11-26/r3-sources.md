# R3: Sources and fact-checking for the autopilot pipeline (2026-11-26)

Evidence labels: VERIFIED = I ran it or read the primary page in this session. REPORTED = taken from search snippets or third-party pages, so confirm before relying on it.

Environment limits: the sandbox proxy blocked direct fetches of wikipedia.org, brave.com, docs.tavily.com, worldbank.org, unctad.org and wikidata.org (HTTP 403 or ENOTFOUND). Only pypi.org and WebSearch worked. Every API-behaviour claim below is therefore REPORTED or comes from API documentation I know, and is marked as such. Nothing here was live-tested against the services. Run the five-minute smoke tests in section 7 from a GitHub Actions runner before building on any of it.

## 0. What the repo does today (VERIFIED, read from source)

- `research.py`: `list=search` with `srlimit=3`, then `prop=extracts&explaintext=1` per title. There is no `exintro`, so this returns the whole article as plain text. The cache stores the full text.
- `script.py`: `SOURCE_CHARS = 6000`. The prompt gets `s.text[:6000]` per source, so about 18k characters of mostly lead and history in total.
- `checks.py::check_claims`: `_normalise` lowercases, strips punctuation, and collapses whitespace. A quote must then be a substring of the whole cached source text, not just the 6k the model saw. The check is exact apart from that normalisation. Any miss adds an Issue that rejects the script.
- `write_script`: one retry, and only for invalid JSON or too few words. A claims failure presumably sends the pipeline back to a full regeneration.
- `HEADERS` has `User-Agent: autopilot-research/0.1` with no contact. Wikimedia asks for a contact in the UA (REPORTED: https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy). The 2026 rate-limit page also says limits are new and subject to change, and that identified clients get higher limits. Add `(+https://github.com/<owner>/<repo>; contact email)` to the UA.
- Dependencies are only `httpx` and `imageio-ffmpeg`. The optional `voice` extra already pulls CPU torch and spaCy `en_core_web_sm`, so spaCy is already available for NER in the check job at no new cost.

Key observation: the 6k cap, not the fetch, is the bottleneck. The full article is already downloaded and cached. Section-aware selection (sections 1 and 5) therefore needs no new network calls.

## 1. Better free source acquisition

### 1.1 Wikipedia, full articles by section

- Action API `action=parse&page=T&prop=sections` returns the section list (index, level, line, byteoffset). Use `action=parse&page=T&prop=text&section=N&format=json&formatversion=2` for HTML of one section. REPORTED from my knowledge of the API; not live-tested here.
- Simplest change that keeps the existing quote check unchanged: keep `prop=extracts&explaintext=1` (already works for whole articles). The default `exsectionformat` is `wiki`, which gives `== Heading ==` markers (VERIFIED from MediaWiki ApiHelp: https://www.mediawiki.org/wiki/Extension:TextExtracts/en). Split on `^=+ .+ =+$` into sections and rank those. Note the docs say `exchars` is capped at 1,200 and `exintro` limits to the lead, so neither is what the repo uses. The whole-article behaviour of the current call is inferred from the code, not from the docs.
- Drop boilerplate sections before ranking: "See also", "References", "External links", "Further reading", "Notes", "Bibliography", "Gallery".
- Keep the page revision ID (`prop=revisions&rvprop=ids`, or `curid`) and store it in the Source. The CC BY-SA attribution and "this text was true on revision X" provenance then travel with the script.
- Rate and ToS (REPORTED): User-Agent is mandatory. Keep concurrency at 3 or fewer. A 429 means back off. A few calls per video is far below any limit. Text is CC BY-SA, so the video description should credit "Wikipedia contributors" with article titles and links. This is cheap and also helps against the "inauthentic/reused content" angle.
- Search upgrade within Wikipedia: build the query from the topic plus 2-3 LLM-generated sub-questions, and take `srlimit=5` per query. This diversifies away from generic hits without leaving the free tier. The raw topic string as the only query is why the output is generic.
- Wikipedia library: `wikipedia-api` 0.16.0 (2026-09-04, VERIFIED on PyPI) gives sections as a tree. Not needed; raw httpx is already in the repo.

### 1.2 Following an article's cited references

- Pull external links from `action=parse&prop=externallinks` (or the HTML `<cite>` hrefs). REPORTED: expect many to be dead, paywalled, bot-blocked, or PDFs.
- Practical filter: allowlist domains (see section 2: `.gov`, `.int`, `unctad.org`, `imo.org`, `oecd.org`, `worldbank.org`, `bts.gov`, `maritime.dot.gov`, port-authority domains, plus `*.edu`). Fetch at most 5, with a timeout of 10 s. Extract with trafilatura. Skip if under 1,500 chars.
- Value: moderate. The best references for shipping are exactly the section 2 sources, so it is simpler to fetch those directly by topic (a lookup table of topic keyword to URL), which avoids the dead-link lottery.
- Caveat for the quote check: the quote must be found in the extracted text. Cite using the same extractor output that the model saw, and cache that text. Never re-extract at check time with a different version, or quotes drift.

### 1.3 Free web search APIs usable from CI (all REPORTED unless noted; terms change often)

| Service | Free allowance | Notes for CI at $0 |
|---|---|---|
| Brave Search API | REPORTED: the old free plan (2,000 to 5,000 queries/month) was removed in Feb 2026 and replaced by $5/month credit (about 1,000 queries) on metered billing. Credit card required, and attribution to Brave is reportedly required. Sources disagree on rate limits. | Not $0-safe: a card on file and uncapped overage. See https://www.activepieces.com/blog/brave-search-api-pricing-plans-limits-cost-2026 and https://www.firecrawl.dev/blog/brave-search-api-alternatives. Could not open brave.com/api (blocked), so the official terms are UNVERIFIED. |
| Tavily | REPORTED: free "Researcher" plan, 1,000 credits/month, no card (docs.tavily.com/documentation/api-credits via search snippet). Python client `tavily-python` 0.8.5 (2026-10-06, VERIFIED on PyPI). A basic search is 1 credit per a third-party write-up. | Best fit by quota: 1 search per video at 1 credit, and an extract call returns cleaned page text. Use `include_domains` for the allowlist. Could not read the official credits page, so cost per call is UNVERIFIED. |
| Exa | REPORTED: $20 signup credit plus $10/month; older 20k/month free tier replaced in July 2026. `exa-py` 2.29.0 (2026-11-19, VERIFIED on PyPI). | Neural search plus full-text contents in one call. Good for "find the explainer article". Quota terms conflict between pages. |
| Serper.dev | REPORTED: 2,500 one-time free queries, with no renewal per some sources. | Fine as a backup, not a renewing free tier. |
| Jina Reader / `s.jina.ai` | REPORTED: Reader works without a key at about 20 requests/minute; a key tracks limits by key, not by IP. | Free page-to-markdown fallback (`https://r.jina.ai/<url>`) for pages that trafilatura cannot fetch. Not a search engine at $0 without a key. Sends your URLs to a third party. |
| `ddgs` (renamed from `duckduckgo-search`) | `ddgs` 9.16.1 (2026-10-23, VERIFIED on PyPI); the old package is deprecated (last release 2025-07). Scrapes DuckDuckGo, no key. | REPORTED: rate limits and IP blocks are common, and an empty result list often means a block. GitHub runner IPs are shared cloud ranges, so expect flakiness (my inference). Use only as a last-resort fallback, with retries, and treat an empty result as failure. ToS grey area. |
| SearXNG | Self-hosted, free. REPORTED: JSON output is off by default (`search.formats`), and public instances often disable JSON or rate-limit bots. | You can run it as a service container in the workflow with `limiter: false` and JSON enabled. It still scrapes upstream engines from the runner IP, so the blocks that hit ddgs can recur (unverified). Higher effort. |
| Gemini "Grounding with Google Search" | REPORTED and conflicting: 5,000 prompts/month free (shared across Gemini 3) on the pricing page, then $14 per 1,000 queries. Older posts say 1,500 requests/day. Users report no grounding allowance on the free tier for Gemini 3 models and 429s. See https://discuss.ai.google.dev/t/grounding-with-google-search-5-000-free-prompts-month-is-the-quota-scoped-per-project-or-per-billing-account/134866 and https://discuss.ai.google.dev/t/google-search-grounding/191945 | Not recommended as the source of record. Grounded answers give URLs plus model-written text, not the verbatim text your quote check needs. It could be used only as a URL-discovery step, then you fetch and extract the pages yourself. Unreliable free quota. |

Recommendation: Tavily (primary, 1 call per video, allowlisted domains) with Wikipedia as the always-on base, and ddgs as an optional no-key fallback. Pin everything behind a `try/except` that degrades to Wikipedia-only, so the pipeline never fails because a search quota ran out. Store the key as a GitHub secret. I could not verify any ToS wording directly, so read each vendor's current terms on storing and republishing results before use. Quoting 20+ char snippets in a transformative video is low risk, but that is a legal judgement for the owner.

## 2. Authoritative free shipping and maritime sources

Access to these sites was blocked in the sandbox. Everything below is REPORTED from search results unless stated.

| Source | What it offers | Access | Licence and notes |
|---|---|---|---|
| UNCTAD Review of Maritime Transport (RMT) 2025 | Annual report with chapters as separate PDFs, e.g. https://unctad.org/system/files/official-document/rmt2025ch1_en.pdf through ch5 (URLs seen in search results) | Stable PDF URLs, text-extractable. Pull chapter PDFs and extract with `pypdf`/`pdfminer`. | The overview PDF states open access under CC BY 3.0 IGO (http://creativecommons.org/licenses/by/3.0/igo/), per the snippet. Check the individual chapters. Good quotable prose with figures. |
| UNCTADstat | Stats behind the RMT (fleet, trade volumes, port calls, liner connectivity) | I found no confirmation of an API or bulk CSV. The site is an interactive data centre. UNVERIFIED. | Use for numbers by downloading CSVs manually once, or cite RMT text instead. Do not plan on a CI-stable API. |
| World Bank Container Port Performance Index (CPPI) | Annual ranking of container ports; reports and a methodology note | PDF reports at documents1.worldbank.org / openknowledge.worldbank.org; landing page https://www.worldbank.org/en/topic/transport/publication/cppi | Licences vary by edition: 2021 is CC BY 3.0 IGO, 2024 is CC BY-NC 3.0 IGO (non-commercial; a monetised YouTube channel is a risk). No CPPI API found. |
| World Bank Indicators API | Country-level series (e.g. liner shipping connectivity, container port traffic) | The v2 JSON API at api.worldbank.org is real, but I could not confirm indicator codes here (my earlier guess `IS.SHP.GCNW.XQ` is UNVERIFIED by search). Look codes up in the indicator catalogue first. | Datasets are typically CC BY 4.0, but confirm per dataset. |
| US BTS Port Performance Freight Statistics Program | Port capacity, throughput, vessel call data for US ports; annual report to Congress | Socrata datasets on data.transportation.gov: `mign-rc8p` (PPFSP, updated yearly, last modified 2026-02-17 per the catalog snippet), `5rpz-kgm9` (Port Data, CSV export), `xqz2-92fw` (port performance measures). Standard Socrata SODA JSON/CSV endpoints, no key needed for light use. Endpoints not live-tested. | US federal government data, normally public domain. Contact: portstatistics@dot.gov. Source: https://catalog.data.gov/dataset/port-data and the BTS tech docs https://www.bts.gov/PPFS-Tech-Docs |
| MARAD | US Waterborne Foreign Trade, US-flag fleet, port stats | I did not research it. UNVERIFIED. | US federal government. |
| IMO | Conventions, MARPOL, SOLAS summaries, GHG strategy | Mostly HTML pages on imo.org; some PDFs gated. Not researched. | Use the "Brief history" and convention pages as clean text. Copyright is IMO's; quoting short passages is OK, but check. |
| OECD (ITF Transport Outlook, maritime) | Reports and a data explorer (SDMX API) | Not researched here. UNVERIFIED. | OECD data has an open licence with attribution. |
| Wikidata | Structured facts: ship IMO numbers, dimensions, port coordinates, ship launch dates | SPARQL endpoint and `wbgetentities` API (not tested here: blocked) | CC0. Use for numeric facts about named things (e.g. Ever Given length 400 m). Each fact is a triple, so `entity.property = value` is auditable, which makes it good for the check in section 4(b). |
| Port authority sites (Rotterdam, Singapore MPA, Los Angeles/Long Beach) | Annual throughput releases, press pages | HTML, clean enough for trafilatura | Copyright is theirs; use for facts and short quotes. No stable API. |

Practical shortlist for a topic-agnostic pipeline: (1) UNCTAD RMT chapter PDFs as a fixed "base library" cached in the repo or in Actions cache, retrieved with BM25 (section 5); (2) BTS Socrata for US port numbers; (3) Wikidata for entity facts; (4) Wikipedia for narrative. A static curated URL list per sub-topic beats open-ended web search for factual precision and stability.

## 3. Text extraction (maintenance status VERIFIED from PyPI JSON on 2026-11-26)

| Library | Latest release | Python | Assessment |
|---|---|---|---|
| trafilatura | 2.4.0, 2026-11-23 | >=3.10 | Actively maintained (released 3 days ago). Self-published benchmarks put it first (F about 0.91 vs readability-lxml about 0.80, newspaper3k about 0.71, jusText about 0.74) per https://trafilatura.readthedocs.io/en/latest/evaluation.html (REPORTED, old versions). Handles HTML and also takes a URL, outputs text/markdown with metadata. |
| readability-lxml | 0.9, 2026-08-27 | >=3.8.2 | Maintained, and fine for article pages. Returns HTML that you still have to strip, so more glue code. Slightly lower scores in the benchmark above. |
| newspaper4k | 0.9.6.1, 2026-11-01 | >=3.10 | Maintained fork. A small single-author 2026 test (22 fixtures) reported it with zero boilerplate leak and 0.9865 recall (REPORTED: https://thunderbit.com/blog/article-extraction-libraries-compared; treat as weak evidence). Heavier dependency tree (nltk and others). |
| jusText | 3.0.2, 2025-02-25 | n/a | Stable but slower-moving. Needs tuning. |
| Current `html.parser` strip | n/a | n/a | Keeps nav, cookie banners, footers and menus, which dilute the 6k window and can make quotes land in boilerplate. |

Recommendation: trafilatura. `trafilatura.extract(html, include_comments=False, include_tables=True, favor_precision=True, output_format="txt")` after `httpx` fetch (keep your own fetch for the UA, caching and timeouts). Fall back to your current strip if it returns None. The repo requires Python `>=3.12,<3.13`, which all of these support. Tables matter for shipping statistics, hence `include_tables`.

```python
import trafilatura
def _page_text(url, client):
    r = client.get(url, headers=HEADERS, follow_redirects=True, timeout=20)
    r.raise_for_status()
    if "pdf" in r.headers.get("content-type", ""):
        return _pdf_text(r.content)          # pypdf, for UNCTAD/CPPI chapters
    text = trafilatura.extract(r.text, include_tables=True, favor_precision=True,
                               include_comments=False, deduplicate=True)
    return text or _strip_html(r.text)
```

## 4. Fact-check improvements, ranked by cost

### (a) Deterministic quote repair (lowest cost, highest payoff for the "near-miss rejects script" problem)

Idea: when `quote not in source`, locate the best-matching span in the source and replace `claim.quote` with the exact source substring, if similarity is high enough. The check then passes without calling the LLM again. This is a repair, not a loosening: the final stored quote is verbatim by construction.

Library: `rapidfuzz` 3.14.6 (2026-08-30, VERIFIED on PyPI; wheels for CPython 3.12). `fuzz.partial_ratio_alignment(needle, haystack)` returns the score and start/end of the best window. I ran this one test in the sandbox (VERIFIED): a quote with a dropped comma, a spelling slip ("artifical"), a hyphen split ("sea level") and a dropped word ("Sea") against a source sentence gave score 92.5 and returned the span `'The Suez Canal, opened in 1869, is an artificial sea-level waterway in Egypt, connecting the Mediterranean Sea'`. The span stopped short of the model's last words, so snap to boundaries and extend (below).

Design notes:
- Work in the raw source, not the normalised text, so the substituted span is real source text. Either (i) search the raw lowercased text, or (ii) keep an index map from normalised to raw offsets. Simplest: build the normalised text char by char while recording `raw_index[i]` for each kept char.
- Snap the span outward to word boundaries, then optionally to sentence boundaries (previous `. ` and next `. `). Cap at about 1.3x the quote length, so a repaired quote does not balloon.
- Thresholds (my suggestions, to be tuned on stored runs; I did not measure them on your data):
  - score >= 95: accept silently (punctuation and case differences only; your normaliser already handles these).
  - 85 <= score < 95: accept and log as "repaired", and require the numeric guard below.
  - score < 85: reject, or send only the failing claims back to the LLM (section 4(d)).
- Numeric guard (important): all digit sequences in the model quote and in the matched span must be equal as multisets. A near-miss that changes "1869" to "1896" must not be repaired silently. Also require that negation tokens ("not", "no", "never", "without") are the same.
- `claim.text` (the paraphrase) is untouched, so repair only fixes the evidence string.
- Only search the source named by `source_url`. If it fails, optionally try the other sources, because models often cite the wrong URL. If another source matches at 95+, fix `source_url` too.
- Cost: pure CPU, milliseconds. `partial_ratio_alignment` on a quote of about 200 chars against a 100k-char source is in the tens of milliseconds (my expectation; not benchmarked here).

```python
from rapidfuzz import fuzz
import re

def repair_quote(quote, source_text, hi=95, lo=85):
    q = " ".join(quote.split())
    a = fuzz.partial_ratio_alignment(q.lower(), source_text.lower(), score_cutoff=lo)
    if a is None:
        return None
    s, e = a.dest_start, a.dest_end
    # snap outward to word boundaries
    while s > 0 and not source_text[s-1].isspace(): s -= 1
    while e < len(source_text) and not source_text[e].isspace(): e += 1
    span = source_text[s:e].strip()
    nums = lambda t: sorted(re.findall(r"\d[\d,.]*", t))
    if nums(span) != nums(q):
        return None                      # never repair a changed number
    if len(span) > 1.4 * len(q) or len(span) < 0.7 * len(q):
        return None
    return span, a.score
```

In `check_claims`: on miss, call `repair_quote(c.quote, s.text)`; if it returns a span, set `c.quote = span`, record an informational Issue (category "claims_repaired", not blocking), and continue. `difflib.SequenceMatcher.find_longest_match` is a stdlib alternative with no dependency, but it finds the longest exact block, not the best fuzzy window, and is O(n*m) on long text. Use rapidfuzz.

### (b) Numbers, dates and proper nouns in the narration (low cost, catches the biggest unchecked gap)

Today only `claims[].quote` is verified. The narration (what viewers hear) is free text. Check that every checkable token in the narration is supported by the sources or by the claims' quotes.

Algorithm:
1. Extract numeric facts from each narration sentence with regexes: years `\b(1[5-9]\d\d|20\d\d)\b`, percentages `\d+(\.\d+)?\s?(%|percent)`, quantities with units/scales `\d[\d,]*(\.\d+)?\s*(million|billion|trillion|thousand|TEU|tonnes?|tons?|km|miles?|metres?|meters?|feet|knots?|ships?|vessels?)`, and spelled numbers ("twelve", "a third") via a small word map.
2. Normalise each to `(value, unit)`: strip commas, expand "1.2 billion" to 1.2e9, convert TEU/tonne variants where units are stated identically; do not convert across units, since that invites false matches.
3. Build the same set from all source texts (the full cached text, not the 6k window, to limit false rejections but see 5 for retrieval relevance).
4. A narration number passes if there is a source number with the same unit and `abs(a-b) <= tol * max(|a|,|b|)`. Suggested tolerances (my suggestion): years, exact; counts below 1,000, exact; other values 1% for "about/around/roughly/nearly/over" hedges, 0.5% otherwise (so "12%" does not match "12.4%" unless hedged, and "1.2 billion" matches "1,230,000,000" if hedged).
5. Allow derived numbers only if the LLM flagged them, by adding an optional `derived: true` field with the calculation to the claim schema. Otherwise a mismatch is an issue.
6. Proper nouns: use spaCy (already in the optional `voice` extra: `en_core_web_sm` 3.8.0). Take entities of types PERSON, ORG, GPE, LOC, FAC, EVENT, NORP, PRODUCT, DATE, CARDINAL. For each, require a case-insensitive fuzzy match with the sources' text (rapidfuzz `partial_ratio >= 90`, or normalised exact). Ignore a generic stoplist (e.g. "Earth", "Europe" appear everywhere). This catches invented ship names, companies and ports.
7. Output: issues grouped as "narration number not in sources: '37 percent' in section 4". Make it blocking only for numbers and years; make entity misses a warning at first, since small spaCy models misclassify.

False-positive handling: expect a noticeable first-week rate. Log all failures to a file and tune. Never use LLM output as the source of truth for the check.

```python
NUM = re.compile(r"(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?P<u>%|percent|million|billion|trillion|teu|tonnes?|tons?|km|miles?|knots?|metres?|meters?)?", re.I)
SCALE = {"million":1e6, "billion":1e9, "trillion":1e12}
def facts(text):
    out = []
    for m in NUM.finditer(text):
        v = float(m["n"].replace(",", ""))
        u = (m["u"] or "").lower()
        v *= SCALE.get(u, 1); u = "pct" if u in ("%","percent") else (u if u not in SCALE else "")
        out.append((v, u))
    return out
def supported(v, u, src_facts, hedged=False):
    tol = 0.01 if hedged else 0.005
    return any(u == su and abs(v - sv) <= tol * max(abs(v), abs(sv)) for sv, su in src_facts)
```

(Years must go through an exact-equality branch before this, or tolerance would let 1869 match 1870.)

### (c) Sentence-level entailment (medium cost; use only as a selective second line)

Options (CPU on GitHub-hosted runners, which have 4 vCPU and 16 GB on public repos, REPORTED from https://docs.github.com/en/actions/reference/runners/github-hosted-runners; 2 vCPU and 8 GB on private repos, and `ubuntu-latest` is now Ubuntu 26.04 per https://github.blog/changelog/2026-09-17-ubuntu-26-generally-available-and-latest-migration):
- DeBERTa-v3 MNLI/NLI cross-encoders (base, about 184M params): about 0.1 to 0.3 s per (premise, hypothesis) pair on 4 vCPU at 256 tokens (my estimate, not measured). 512 tokens max per input, so the premise must be a short passage and the hypothesis one sentence. About 1,300 narration words means about 60 sentences, so about 60 pairs is tolerable at 15-30 s total.
- MiniCheck (Tang et al., EMNLP 2024, https://arxiv.org/abs/2404.10774): fact-checking models trained for sentence-vs-document grounding, with the 770M Flan-T5 variant reaching GPT-4-level accuracy on LLM-AggreFact at about 400x lower cost (REPORTED from the paper abstract). Smaller variants (RoBERTa/DeBERTa based) exist; I did not confirm their sizes or CPU latency. Designed for long documents via chunking, which fits our case better than vanilla MNLI.
- Vanilla MNLI weakness (general knowledge, not tested here): trained on short premises, so it over-predicts "neutral" for paraphrase that needs multiple sentences. Expect many false alarms on narration that blends several facts.

Algorithm if adopted:
1. For each narration sentence, retrieve the top 3 source chunks (BM25, section 5) plus the section's claim quotes. Concatenate to at most about 350 tokens as premise.
2. Run the model. Flag sentences with entailment probability below 0.5 AND contradiction probability above 0.3 as "contradicted", and entailment below 0.2 as "unsupported" (thresholds are placeholders; tune on 30-50 hand-labelled sentences from past scripts).
3. Skip opinion, transition and rhetorical-question sentences (heuristic: no digit, no named entity, under 8 words).
4. Gate: only blocking on "contradicted"; "unsupported" produces a report line. The cost of model download is high on CI (hundreds of MB), so cache it with `actions/cache`.

Cost-effectiveness: poorer than (a) and (b) for the failure the owner cares about. Add after (a), (b) and the LLM judge below.

### (d) Other approaches

1. LLM self-audit pass with the same free model (cheap in API terms, one call). Prompt: give the narration sentences numbered, plus the source chunks, and ask for JSON `[{"i": 7, "verdict": "supported|unsupported|contradicted", "quote": "..."}]`, and then run the quote through `repair_quote`/exact check. The quote requirement makes the judge auditable because the judgement is itself grounded. Run it only on sentences that survive (b). Expect the model to be lenient, so treat "supported" as unverified unless the returned quote validates.
2. Targeted regeneration instead of full regeneration: when claims fail after repair, send back only `{section index, failing quote, nearest source span}` and ask for a replacement claim or a rewrite of that section. This replaces the current full LLM regeneration. Structure it as at most 2 repair rounds per run.
3. Claim-first generation: first call extracts 20-30 atomic claims with exact quotes (deterministically verified and repaired), second call writes narration constrained to use only those claims, with each sentence tagged `[c12]`. Check that every narration sentence carries a valid tag and that numbers in the sentence appear in the tagged claim quote. Makes (b) nearly trivial, and gives a per-sentence audit trail. Cost: one extra LLM call and a schema change.
4. Citation-density rule: require at least one validated claim per 120 narration words (you already require one per section), and reject sections with numbers but no claim carrying that number.
5. Cross-source corroboration for headline numbers: require key statistics (those in the title, thumbnail text, or description) to appear in at least 2 sources, or in one primary source from the allowlist. Cheap to implement over the same fact extraction as (b).
6. Title/thumbnail/description check: run the same (b) number check on `title`, `thumbnail_text`, `description` and `shorts`; today only the narration is considered even by the policy prompt.

Suggested order of work: (a) repair, then (b) numbers and years, then the targeted regeneration, then the LLM audit with quote requirement, and NLI last.

## 5. Relevant-chunk selection instead of the first 6k characters

Goal: give the model the most relevant 15-20k characters total across sources.

Recommended: BM25 with chunking. No GPU and no model download.

- Library status (VERIFIED on PyPI): `rank-bm25` 0.2.2 was last released 2022-02-16 (stale, but it is a single small file and still works). `bm25s` 0.3.16 (2026-10-28) is maintained and faster, and needs numpy/scipy only. Either is fine. A 100-line pure-Python BM25 with no dependency is also reasonable for 3-10 documents.
- Algorithm:
  1. Split each source on section headings (`== X ==`), then into chunks of about 800-1,200 chars on paragraph boundaries, carrying the section title as a prefix in the BM25 text (not in the quote text).
  2. Query = topic + the channel angle/playbook keywords + 2-3 LLM sub-questions from a cheap first call ("list 5 questions a viewer would want answered about this topic"). Multi-query retrieval fights the generic-video problem directly.
  3. Score all chunks with BM25 (k1=1.5, b=0.75). Take the top chunks until the budget of 16-20k chars is reached, with a cap of about 40% from any one source and at least 2 chunks from each source. Apply reciprocal-rank fusion across the sub-questions.
  4. MMR-style de-duplication (skip a chunk if its 5-word-shingle Jaccard with an already selected chunk exceeds 0.5; you already have `_shingles` in checks.py).
  5. Always include the lead paragraph (first 1,000 chars) of each article for context, then reorder selected chunks into original document order.
  6. Boost chunks that contain numbers, dates or units (a small additive bonus, about +10%), because the video needs concrete facts.
- Keep the quote check against the full source text, as now. Only the prompt window changes.

```python
import bm25s, re
def select(sources, queries, budget=18000):
    chunks = []   # (url, title, text)
    for s in sources:
        for sec in re.split(r"\n(?==+ .+ =+\n)", s.text):
            head = sec.split("\n", 1)[0]
            if head.strip("= ").lower() in SKIP: continue
            for para in pack_paragraphs(sec, 1000):
                chunks.append((s.url, head, para))
    corpus = bm25s.tokenize([f"{h} {t}" for _, h, t in chunks], stopwords="en")
    r = bm25s.BM25(); r.index(corpus)
    scores = {}
    for q in queries:
        docs, sc = r.retrieve(bm25s.tokenize(q, stopwords="en"), k=min(30, len(chunks)))
        for rank, i in enumerate(docs[0]): scores[i] = scores.get(i, 0) + 1/(60 + rank)
    chosen, used = [], 0
    for i in sorted(scores, key=scores.get, reverse=True):
        if used + len(chunks[i][2]) > budget: continue
        chosen.append(i); used += len(chunks[i][2])
    return [chunks[i] for i in sorted(chosen)]
```

Embeddings alternative: small CPU embedders exist (`fastembed` 0.9.1, 2026-10-24; `model2vec` 0.10.0, 2026-10-11; `sentence-transformers` 6.3.0, 2026-11-11, all VERIFIED on PyPI). For a 100-300 chunk corpus an embedder like bge-small or MiniLM on 4 vCPU takes seconds. The cost is a model download (tens of MB for model2vec static models, up to about 130 MB for bge-small) plus an Actions cache. BM25 is lexical, so it misses paraphrase ("vessel" vs "ship"). Add embeddings only if retrieval quality proves poor, using hybrid BM25 + embedding RRF. For a first iteration BM25 gives most of the gain at near-zero cost, and the multi-query expansion covers the vocabulary gap.

## 6. Ranked recommendations (impact vs effort)

| Rank | Change | Impact | Effort |
|---|---|---|---|
| 1 | Fuzzy quote repair with numeric guard (4a) | Very high: removes the main full-regeneration trigger | Low: about 40 lines, +`rapidfuzz` |
| 2 | Section-aware BM25 chunk selection to 16-20k chars with multi-query (5) | High: fixes generic output, no new network | Low-medium |
| 3 | Narration number/year check against full sources, plus title/description/shorts (4b, 4d6) | High: closes the unchecked-narration gap | Low-medium |
| 4 | Targeted per-claim repair loop rather than full regeneration (4d2) | High: saves LLM calls and runtime | Medium |
| 5 | trafilatura for owner URLs and fallback pages (3) | Medium | Low |
| 6 | Tavily search (1 call/video, allowlisted domains) plus fixed authoritative library (UNCTAD RMT chapters, BTS Socrata, Wikidata) | Medium-high for non-generic content | Medium; ToS and quota terms need owner confirmation |
| 7 | Wikipedia UA with contact, revision IDs, CC BY-SA credit line | Medium (compliance) | Very low |
| 8 | Claim-first generation with sentence tags (4d3) | High but invasive | Medium-high |
| 9 | NLI/MiniCheck entailment (4c) | Medium, many false alarms | High on CI (model, cache, tuning) |
| not recommended | Gemini grounding as a source of record; Brave as a "free" tier; ddgs as a primary | | |

## 7. Smoke tests to run from a GitHub Actions runner before building (none were possible in the sandbox)

1. `curl -A "autopilot (contact)" 'https://en.wikipedia.org/w/api.php?action=parse&page=Container_ship&prop=sections&format=json'` returns sections; and the existing extract call returns a full article of over 30k chars.
2. A Tavily search with `include_domains=["unctad.org"]` returns usable `content`, and the credit counter drops by 1.
3. `ddgs.text("container shipping")` returns non-empty results from a runner (otherwise drop the fallback).
4. Socrata: `https://data.transportation.gov/resource/mign-rc8p.json?$limit=3` responds.
5. `trafilatura.extract` on an UNCTAD press page and on one RMT chapter PDF (via pypdf) gives clean text.

## Source list

- Repo files read: /home/user/youtube-autopilot/src/autopilot/research.py, checks.py, script.py, and pyproject.toml.
- PyPI JSON API, queried 2026-11-26 (trafilatura, readability-lxml, newspaper4k, justext, rapidfuzz, rank-bm25, bm25s, ddgs, duckduckgo-search, tavily-python, exa-py, wikipedia-api, sentence-transformers, model2vec, fastembed): https://pypi.org/pypi/<name>/json
- rapidfuzz alignment test: run locally in the scratchpad venv (rapidfuzz from PyPI).
- https://www.mediawiki.org/wiki/Extension:TextExtracts/en (extracts parameters, REPORTED via search)
- https://www.mediawiki.org/wiki/Wikimedia_APIs/Access_policy (UA requirement, REPORTED)
- https://trafilatura.readthedocs.io/en/latest/evaluation.html
- https://thunderbit.com/blog/article-extraction-libraries-compared
- https://www.activepieces.com/blog/brave-search-api-pricing-plans-limits-cost-2026
- https://www.firecrawl.dev/blog/brave-search-api-alternatives
- https://www.firecrawl.dev/blog/best-free-web-search-apis
- https://docs.tavily.com/documentation/api-credits (snippet only; page blocked)
- https://exa.ai/docs/reference/pricing (snippet only)
- https://discuss.ai.google.dev/t/grounding-with-google-search-5-000-free-prompts-month-is-the-quota-scoped-per-project-or-per-billing-account/134866
- https://discuss.ai.google.dev/t/google-search-grounding/191945
- https://unctad.org/system/files/official-document/rmt2025overview_en.pdf (CC BY 3.0 IGO notice, via snippet)
- https://www.worldbank.org/en/topic/transport/publication/cppi
- https://catalog.data.gov/dataset/port-data and https://www.bts.gov/PPFS-Tech-Docs
- https://arxiv.org/abs/2404.10774 (MiniCheck)
- https://docs.github.com/en/actions/reference/runners/github-hosted-runners and https://github.blog/changelog/2026-09-17-ubuntu-26-generally-available-and-latest-migration
- ddgs behaviour: https://github.com/FoundationAgents/MetaGPT/issues/1567 and https://pypi.org/project/ddgs/
