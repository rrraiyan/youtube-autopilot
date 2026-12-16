"""Timing for a narrated video: sentences, shots, captions, on-screen numbers and Short spans.

Everything here is plain arithmetic on real sentence lengths (each sentence is spoken on its own),
so cuts, captions and Shorts never land in the middle of a word.
"""
import re
from dataclasses import dataclass, field
from typing import NamedTuple

from autopilot.align import Word, _norm
from autopilot.checks import _normalise
from autopilot.models import Short

FPS = 30
GAP_SENTENCE = 0.25  # silence after each sentence
GAP_SECTION = 0.6  # silence after the last sentence of a section
MIN_SHOT, MAX_SHOT = 4.0, 8.0


class Pacing(NamedTuple):
    """How long a picture stays on screen, in seconds."""
    min_shot: float
    max_shot: float


LONG, REEL = Pacing(MIN_SHOT, MAX_SHOT), Pacing(2.0, 3.0)  # a profile's [pacing] may change either
MIN_FRAGMENT_WORDS = 3
SHORT_MIN, SHORT_MAX = 30.0, 60.0  # whole Short, cards included
END_CARD = 2.0

_SPLIT = re.compile(r"(?<=[.!?])\s+")
_UNITS = (
    r"%|per ?cent|percent|million|billion|trillion|thousand|hundred|km|kilometres|kilometers|miles|metres|meters|"
    r"feet|tonnes|tons|years|days|hours|degrees|ships|people"
)
_NUMBER = re.compile(rf"\b(\d{{1,3}}(?:,\d{{3}})+|\d+(?:\.\d+)?)\s?({_UNITS})(?![\w])", re.IGNORECASE)
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Za-z]\.){2,}|\b(?:Mr|Mrs|Ms|Dr|St|Mt|vs|etc|No|approx|Jr|Sr)\.)$")
_YEAR = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")


def snap(seconds: float) -> float:
    return round(seconds * FPS) / FPS


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SPLIT.split(text.strip()) if p.strip()]
    merged: list[str] = []
    for part in parts:
        # "U.S." or "Dr." is not a sentence end; tiny pieces join the sentence before
        if merged and (_ABBREVIATION.search(merged[-1]) or part[:1].islower()):
            merged[-1] = f"{merged[-1]} {part}"
        elif merged and len(merged[-1].split()) < MIN_FRAGMENT_WORDS:
            merged[-1] = f"{merged[-1]} {part}"
        elif merged and len(part.split()) < MIN_FRAGMENT_WORDS:
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return merged


@dataclass
class Spoken:
    section: int
    text: str
    start: float
    end: float  # end of speech, before the silence that follows
    words: list[Word] = field(default_factory=list)  # when each word is said, on the whole timeline; empty: spread by letters


def layout(
    durations: list[list[float]], texts: list[list[str]], words: list[list[list[Word]]] | None = None,
) -> tuple[list[Spoken], list[tuple[float, float]]]:
    """Place every sentence on one timeline. Returns sentences and (start, end) per section.

    `words` holds each sentence's word times from the start of its own recording; they move onto the timeline.

    Sections tile the timeline exactly; a section ends after the silence that follows its last sentence.
    """
    spoken, bounds, t = [], [], 0.0
    for n, (lengths, lines) in enumerate(zip(durations, texts)):
        start = t
        for i, (length, line) in enumerate(zip(lengths, lines)):
            mine = [Word(w.text, t + w.start, t + w.end) for w in words[n][i]] if words else []
            spoken.append(Spoken(n, line, t, t + length, mine))
            t += length + (GAP_SECTION if i == len(lengths) - 1 else GAP_SENTENCE)
        bounds.append((start, t))
    return spoken, bounds


def gaps_after(lengths_per_section: list[list[float]]) -> list[list[float]]:
    return [[GAP_SECTION if i == len(s) - 1 else GAP_SENTENCE for i in range(len(s))] for s in lengths_per_section]


PHRASE_MAX, PHRASE_MIN = 12, 4  # words in one phrase picture: about 4 s at most, never a scrap
LEAD = 0.12  # a phrase's picture comes this much before its first word, as an editor cuts
_JOINS = {"and", "but", "while", "which", "because", "so", "then", "where", "when", "until", "after", "before", "as", "yet",
          "or", "whose", "who", "that", "with", "using", "leaving", "making"}
_BEFORE = {"over", "in", "to", "of", "for", "at", "on", "from", "across", "into", "under", "through", "by", "during", "inside"}


def _spoken_words(sentence: str) -> tuple[list[str], set[int]]:
    """The sentence's words that are said (as the aligner counts them) and the indexes a dash or similar stands before."""
    words, breaks = [], set()
    for token in sentence.split():
        if _norm(token):  # the aligner's own word test, so the counts match its word times
            words.append(token)
        elif words:
            breaks.add(len(words))  # a lone "-" or "—" between words: a natural place to cut
    return words, breaks


def phrases(sentence: str, max_words: int = PHRASE_MAX, min_words: int = PHRASE_MIN) -> list[tuple[int, str]]:
    """The sentence cut into phrases of at most `max_words` words (none under `min_words`), each as (index of its first spoken
    word, text). Cuts go after a comma, semicolon or colon, before a dash, else before a joining word ("and", "which"),
    else at max_words. 16 Dec: one picture per sentence lagged behind the narration in long sentences."""
    words, breaks = _spoken_words(sentence)
    starts = [0]
    while len(words) - starts[-1] > max_words:
        a = starts[-1]
        cands = range(a + min_words, min(a + max_words, len(words) - min_words) + 1)
        punct = [j for j in cands if words[j - 1][-1:] in ",;:" or j in breaks]
        joins = [j for j in cands if words[j].lower().strip("\"'(") in _JOINS]
        before = [j for j in cands if words[j].lower() in _BEFORE]
        rest = len(words) - a
        # the latest cut of the best kind keeps phrases long; with none, a full phrase or two halves
        best = (punct or joins or before or [a + (max_words if rest >= max_words + min_words else rest // 2)])[-1]
        starts.append(best)
    if len(starts) > 1 and len(words) - starts[-1] < min_words:
        starts.pop()
    return [(a, " ".join(words[a:b])) for a, b in zip(starts, starts[1:] + [len(words)])]


def phrase_starts(sentence: "Spoken") -> list[tuple[float, str]]:
    """(time its first word is said, text) of every phrase of a spoken sentence; word times when the aligner gave one per word,
    else shared out by letters over the sentence."""
    found = phrases(sentence.text)
    words, _ = _spoken_words(sentence.text)
    out = []
    for first, text in found:
        if len(sentence.words) == len(words):
            t = sentence.words[first].start
        else:
            total = sum(len(w) for w in words) or 1
            t = sentence.start + (sentence.end - sentence.start) * sum(len(w) for w in words[:first]) / total
        out.append((t, text))
    return out


def plan_phrase_shots(sentences: list["Spoken"], start: float, end: float, min_shot: float) -> list[tuple[float, float, int]]:
    """[start, end) cut where each phrase begins (LEAD early): (from, to, index of the phrase in the section's phrase list).
    A phrase shorter than `min_shot` joins the shot before it (the first one joins the next)."""
    marks = []  # (cut time, phrase index)
    k = 0
    for s in sentences:
        for t, _ in phrase_starts(s):
            marks.append((max(start, t - LEAD), k))
            k += 1
    if not marks:
        return [(snap(start), snap(end), 0)] if end > start else []
    marks[0] = (start, marks[0][1])
    shots = []
    for n, (t, idx) in enumerate(marks):
        b = marks[n + 1][0] if n + 1 < len(marks) else end
        if shots and b - t < min_shot:
            a, _, keep = shots[-1]
            shots[-1] = (a, b, keep)
        elif shots and shots[-1][1] - shots[-1][0] < min_shot and len(shots) == 1:
            shots[-1] = (shots[-1][0], b, idx)  # the section's first phrase was too short: it joins this one
        else:
            shots.append((t, b, idx))
    out = [(snap(a), snap(b), idx) for a, b, idx in shots]
    return [(a, b, idx) for a, b, idx in out if b > a]


def plan_shots(sentences: list[Spoken], start: float, end: float, pacing: Pacing = LONG) -> list[tuple[float, float]]:
    """Cut [start, end) into shots of about pacing.min_shot to pacing.max_shot seconds, cutting where a sentence begins."""
    min_shot, max_shot = pacing
    cuts = [s.start for s in sentences if start < s.start < end]
    shots, shot_start = [], start
    for i, cut in enumerate(cuts):
        length = cut - shot_start
        next_cut = cuts[i + 1] if i + 1 < len(cuts) else end
        if length >= min_shot and (next_cut - shot_start > max_shot or length >= max_shot * 0.75):
            shots.append((shot_start, cut))
            shot_start = cut
    if shots and end - shot_start < min_shot / 2:
        shots[-1] = (shots[-1][0], end)  # a tiny last piece joins the shot before
    else:
        shots.append((shot_start, end))
    # a single long sentence still gets new pictures every max_shot seconds
    result = []
    for a, b in shots:
        pieces = max(1, int((b - a) // max_shot) + (1 if (b - a) % max_shot > 0.5 else 0))
        step = (b - a) / pieces
        result += [(a + k * step, a + (k + 1) * step) for k in range(pieces)]
    snapped = [snap(a) for a, _ in result] + [snap(end)]
    return [(snapped[k], snapped[k + 1]) for k in range(len(result)) if snapped[k + 1] > snapped[k]]


def callout(sentence: str) -> str | None:
    """A number worth showing on screen: a number with its unit, a percentage or a year. None if there is none."""
    m = _NUMBER.search(sentence)
    if m:
        unit = m.group(2)
        return f"{m.group(1)}{'%' if unit == '%' else ' ' + unit}"
    m = _YEAR.search(sentence)
    return m.group(1) if m else None


@dataclass
class Cue:
    start: float
    end: float
    text: str


def cues(sentences: list[Spoken], max_words: int) -> list[Cue]:
    out = []
    for s in sentences:
        words = s.text.split()
        chunks = [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]
        total = sum(len(c) for c in chunks) or 1
        done = 0
        for chunk in chunks:
            a = s.start + (s.end - s.start) * done / total
            done += len(chunk)
            out.append(Cue(a, s.start + (s.end - s.start) * done / total, chunk))
    return out


def _timestamp(seconds: float) -> str:
    ms = max(0, round(seconds * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def srt(all_cues: list[Cue], window_start: float, window_end: float) -> str:
    inside = [c for c in all_cues if c.end > window_start and c.start < window_end]
    return "\n".join(
        f"{n}\n{_timestamp(max(c.start, window_start) - window_start)} --> "
        f"{_timestamp(min(c.end, window_end) - window_start)}\n{c.text}\n"
        for n, c in enumerate(inside, 1)
    )


@dataclass
class Span:
    section: int  # the section the Short starts in; names the file short_<section>.mp4
    start: float
    end: float  # end of the spoken part; the end card follows
    hook: str = ""  # text for the opening card; empty means the thumbnail text


def _whole_sentences(sentences: list[Spoken], start: float) -> tuple[float, float] | None:
    """(start, end) of whole sentences from start, at most SHORT_MAX with the end card; None when under SHORT_MIN."""
    end = None
    for s in sentences:
        if s.start < start:
            continue
        if s.end - start + END_CARD > SHORT_MAX:
            break
        end = s.end
    if end is None or end - start + END_CARD < SHORT_MIN:
        return None
    return snap(start), snap(end + 0.15)


def short_spans(sentences: list[Spoken], bounds: list[tuple[float, float]], shorts: list[Short]) -> list[Span]:
    """Choose 2 or 3 non-overlapping Shorts of whole sentences, each starting on the sentence its opening names.

    A Short whose opening matches no sentence, runs under SHORT_MIN or overlaps one already chosen starts
    instead at the next section not yet tried. Each Short, end card included, lasts SHORT_MIN to SHORT_MAX seconds.
    """
    spans: list[Span] = []
    tried: set[int] = set()  # sections the fallback has already looked at

    def take(first: int, hook: str) -> bool:
        found = _whole_sentences(sentences, sentences[first].start)
        if found is None or any(found[0] < o.end and o.start < found[1] for o in spans):
            return False
        spans.append(Span(sentences[first].section, found[0], found[1], hook))
        return True

    for short in shorts[:3]:
        opening = f" {_normalise(short.opening)} "
        first = next((i for i, s in enumerate(sentences) if opening.strip() and opening in f" {_normalise(s.text)} "), None)
        if first is not None and take(first, short.hook):
            continue
        for n in range(len(bounds)):
            if n not in tried:
                tried.add(n)
                if take(next(i for i, s in enumerate(sentences) if s.section == n), ""):  # not the sentence the hook was written for
                    break
    return spans
