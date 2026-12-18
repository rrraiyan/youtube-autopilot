import json
import re
import shutil
import subprocess
from pathlib import Path

import imageio_ffmpeg

from autopilot.llm import LLM
from autopilot.models import Issue, Script, Source

MIN_QUOTE_CHARS = 20
MIN_CLAIMS = 3
MIN_WORDS, MAX_WORDS = 850, 1600
MAX_TITLE, MAX_DESCRIPTION, MAX_TAG_CHARS = 100, 5000, 500
MIN_SECTIONS, MAX_SECTIONS = 6, 10
SHINGLE_WORDS = 5

POLICY_PROMPT = """Review this YouTube video script. List problems in these areas: medical, legal or \
financial advice; a misleading title; hate or harassment; content unsafe for advertisers.
Answer with a JSON list of {{"detail": "..."}} objects, one per problem, or [] if there are none.

TITLE: {title}

NARRATION:
{narration}
"""

FACTS_PROMPT = """Review the facts of this YouTube video script. Report only these two kinds of problem:
1. A claim whose text plainly contradicts its quote.
2. A sentence of the narration that states a theory, guess or "what if" as if it were fact, without saying it is one.
Report nothing else: not style, not missing detail, not anything you merely doubt.
Answer with a JSON list of {{"detail": "..."}} objects, one per problem, or [] if there are none.

CLAIMS (each is a claim, then the source quote that is meant to support it):
{claims}

NARRATION:
{narration}
"""

PLAIN = str.maketrans(
    {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-"}
)


def _normalise(text: str) -> str:
    # Words only: models re-punctuate quotes (an added comma, ' for "), which is not invention.
    return " ".join(re.sub(r"[^\w\s]", "", text.translate(PLAIN).lower()).split())


def trim_joined_quotes(script: Script, sources: list[Source]) -> int:
    """A claim quote that joins places with "[...]" or "..." (against the writer's rules; sometimes from two sources) becomes
    its longest piece that is in the claim's own source word for word: one continuous run, as check_claims requires. Pieces not
    in that source are dropped, never kept. The fact review then judges the claim against that piece (and the writer repairs it
    when it no longer holds). A quote with no such piece is left for check_claims to block. Returns how many were trimmed."""
    texts = {s.url: _normalise(s.text) for s in sources}
    trimmed = 0
    for c in (c for s in script.sections for c in s.claims):
        pieces = [p for p in re.split(r"\[\s*(?:\.\.\.|…)\s*\]|\.\.\.|…", c.quote) if _normalise(p)]
        found = [p for p in pieces if c.source_url in texts and _normalise(p) in texts[c.source_url]]
        if len(pieces) < 2 or not found:
            continue
        best = max(found, key=lambda p: len(_normalise(p))).strip()
        if len(_normalise(best)) >= MIN_QUOTE_CHARS:
            print(f"Claim quote joined {len(pieces)} places; kept its longest piece from its own source: {best[:80]!r}")
            c.quote = best
            trimmed += 1
    return trimmed


def check_claims(script: Script, sources: list[Source]) -> list[Issue]:
    texts = {s.url: _normalise(s.text) for s in sources}
    claims = [c for s in script.sections for c in s.claims]
    issues = []
    for c in claims:
        quote = _normalise(c.quote)
        if c.source_url not in texts:
            issues.append(Issue("claims", f"unknown source: {c.source_url}"))
        elif len(quote) < MIN_QUOTE_CHARS:
            issues.append(Issue("claims", f"quote too short: {c.quote!r}"))
        elif quote not in texts[c.source_url]:
            issues.append(Issue("claims", f"quote not found in source: {c.quote!r}"))
    for n, section in enumerate(script.sections):
        if not section.claims:
            issues.append(Issue("claims", f"section {n} has no claim"))
    if len(claims) < MIN_CLAIMS:
        issues.append(Issue("claims", f"only {len(claims)} claims, need {MIN_CLAIMS}"))
    return issues


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = _normalise(text).split()
    return {tuple(words[i : i + SHINGLE_WORDS]) for i in range(len(words) - SHINGLE_WORDS + 1)}


def check_similarity(script: Script, earlier_narrations: list[str], threshold: float = 0.5) -> list[Issue]:
    mine = _shingles(script.narration())
    issues = []
    for n, earlier in enumerate(earlier_narrations):
        theirs = _shingles(earlier)
        union = mine | theirs
        overlap = len(mine & theirs) / len(union) if union else 0.0
        if overlap > threshold:
            issues.append(Issue("similarity", f"overlap {overlap:.2f} with earlier video {n}"))
    return issues


def check_limits(script: Script) -> list[Issue]:
    issues = []
    words = len(script.narration().split())
    if not MIN_WORDS <= words <= MAX_WORDS:
        issues.append(Issue("limits", f"narration is {words} words, need {MIN_WORDS} to {MAX_WORDS}"))
    if len(script.title) > MAX_TITLE:
        issues.append(Issue("limits", f"title is {len(script.title)} characters, max {MAX_TITLE}"))
    if len(script.description) > MAX_DESCRIPTION:
        issues.append(Issue("limits", f"description is {len(script.description)} characters, max {MAX_DESCRIPTION}"))
    # shortcut: counts tag characters only, YouTube also counts separators; tighten if uploads are rejected
    tag_chars = sum(len(t) for t in script.tags)
    if tag_chars > MAX_TAG_CHARS:
        issues.append(Issue("limits", f"tags total {tag_chars} characters, max {MAX_TAG_CHARS}"))
    if not MIN_SECTIONS <= len(script.sections) <= MAX_SECTIONS:
        issues.append(Issue("limits", f"{len(script.sections)} sections, need {MIN_SECTIONS} to {MAX_SECTIONS}"))
    if len(script.shorts) not in (2, 3):
        issues.append(Issue("limits", f"{len(script.shorts)} shorts, need 2 or 3"))
    for n, section in enumerate(script.sections):
        if not section.narration.strip():
            issues.append(Issue("limits", f"section {n} has empty narration"))
    for n, short in enumerate(script.shorts):
        if not short.opening.strip():  # also what an out-of-range section number in an old package becomes
            issues.append(Issue("limits", f"short {n} has no opening"))
    return issues


def parse_json(answer: str):
    """JSON from a model's answer, with any ``` fence removed."""
    return json.loads(re.sub(r"^```\w*\s*|\s*```$", "", answer.strip()))


def check_facts(script: Script, llm: LLM) -> list[Issue]:
    claims = "\n".join(f"- {c.text} | QUOTE: {c.quote}" for s in script.sections for c in s.claims)
    prompt = FACTS_PROMPT.format(claims=claims, narration=script.narration())
    for attempt in (1, 2):  # an unreadable review is asked for again once, not turned into a problem with the script
        try:
            return [Issue("facts", str(item["detail"])) for item in parse_json(llm.complete(prompt))]
        except (ValueError, TypeError, KeyError):
            if attempt == 1:
                print("Fact review was unreadable; asking once more")
    return [Issue("facts", "fact review unreadable")]


def check_policy(script: Script, llm: LLM) -> list[Issue]:
    prompt = POLICY_PROMPT.format(title=script.title, narration=script.narration())
    for attempt in (1, 2):  # an unreadable answer is asked for again once
        try:
            return [Issue("policy", str(item["detail"])) for item in parse_json(llm.complete(prompt))]
        except (ValueError, TypeError, KeyError):
            if attempt == 1:
                print("Policy check was unreadable; asking once more")
    return [Issue("policy", "policy check unreadable")]


def ffmpeg_exe() -> str:
    return shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


def check_media(path: Path) -> list[Issue]:
    if not path.exists():
        return [Issue("media", f"file missing: {path}")]
    try:
        r = subprocess.run(
            [ffmpeg_exe(), "-v", "error", "-i", str(path), "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
        )
    except subprocess.TimeoutExpired:
        return [Issue("media", f"ffmpeg timed out checking {path}")]
    if r.returncode != 0 or r.stderr.strip():
        return [Issue("media", f"ffmpeg reported a problem: {r.stderr.strip()[:200] or r.returncode}")]
    return []
