import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Callable

import httpx

from autopilot import timeline as tl
from autopilot.checks import check_claims, check_limits, check_media, check_policy, check_similarity
from autopilot.llm import LLM
from autopilot.models import Clip, Issue, Script, Source
from autopilot.package import slugify, write_package
from autopilot.render import STILLS, Overlay, Shot, concat, render_window
from autopilot.research import fetch_sources
from autopilot.script import write_script
from autopilot.voice import Voice, join_wavs, wav_seconds

# find(visual_query, words_of_the_section, clip_files_already_used) -> a new clip, or None
Finder = Callable[[str, set[str], set[str]], Clip | None]

TITLE_SECONDS = 3.0
CALLOUT_SECONDS = 3.5
END_CARD_TEXT = "Full story on the channel"


def _earlier_narrations(out_root: Path, out_dir: Path) -> list[str]:
    earlier = []
    for path in out_root.glob("*/script.json"):
        if path.parent == out_dir:
            continue
        try:
            earlier.append(Script.from_dict(json.loads(path.read_text(encoding="utf-8"))).narration())
        except ValueError:
            continue  # unreadable earlier script: nothing to compare against
    return earlier


def _clear_outputs(out_dir: Path) -> None:
    shutil.rmtree(out_dir / "work", ignore_errors=True)
    for stale in (out_dir / "video.mp4", out_dir / "issues.json", out_dir / "metadata.json", *out_dir.glob("short_*.mp4")):
        stale.unlink(missing_ok=True)


def make_video(
    topic: str, urls: list[str], out_root: Path, cache_dir: Path, playbook: str,
    llm: LLM, voice: Voice, find: Finder, client: httpx.Client, find_image: Finder | None = None,
) -> tuple[Path, list[Issue]]:
    out_dir = out_root / slugify(topic)
    _clear_outputs(out_dir)

    sources = fetch_sources(topic, urls, cache_dir, client)
    script = write_script(topic, sources, playbook, llm)
    # shortcut: compares only against packages still in out/, which is empty on every cloud run; real history arrives with Phase 3 storage
    issues = [
        *check_claims(script, sources),
        *check_similarity(script, _earlier_narrations(out_root, out_dir)),
        *check_limits(script),
        *check_policy(script, llm),
    ]
    if issues:
        write_package(out_dir, script, sources, [], issues, llm.calls)
        return out_dir, issues
    return out_dir, render_package(
        out_dir, script, sources, voice, find, llm.calls, cache_dir / "voice", find_image
    )


def load_package(folder: Path) -> tuple[Script, list[Source]]:
    """Read a saved package back, to render it again without new research or AI calls."""
    script = Script.from_dict(json.loads((folder / "script.json").read_text(encoding="utf-8")))
    sources = []
    for path in sorted((folder / "sources").glob("*.txt"), key=lambda p: int(p.stem)):
        url, _, text = path.read_text(encoding="utf-8").partition("\n\n")
        sources.append(Source(url, url, text))
    return script, sources


STOPWORDS = frozenset(
    "the and that this with from into over under than then they them their there these those what when where which "
    "while who why how about after before because been being were was are for not but its has have had can could "
    "would should will just only also very more most much many some such each every other one two three our your you "
    "his her him she all any out off onto upon like make made makes way ways even still yet across around between "
    "through during without within against along among behind below beside beyond toward towards".split()
)


def _words(text: str) -> set[str]:
    """Content words: lower case, 3+ letters, no filler words, plurals made singular."""
    words = set()
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) > 2 and w not in STOPWORDS:
            words.add(w)
    return words


def _names(text: str) -> bool:
    """Whether a picture description names something specific ("Gatun Lake", "Panama").

    The AI writes general descriptions in lower case, so any capital marks a name. Key words taken from a
    sentence ("Engineers built…") may start with a capital that is not a name, so there the first word
    counts only when it is the only word.
    """
    words = re.findall(r"[A-Za-z]+", text)
    return any(w[0].isupper() for w in words[1:]) or (len(words) == 1 and words[0][0].isupper())


def _keywords(text: str, count: int = 3) -> str:
    """A short search for a sentence that has no picture description: its names, then its longest words."""
    seen: list[tuple[bool, str]] = []
    for n, w in enumerate(re.findall(r"[A-Za-z]+", text)):
        if len(w) > 3 and w.lower() not in STOPWORDS and w.lower() not in {x.lower() for _, x in seen}:
            seen.append((n > 0 and w[0].isupper(), w))  # names (capitalised mid-sentence) say most
    ranked = sorted(seen, key=lambda e: (e[0], len(e[1])), reverse=True)
    return " ".join(w for _, w in ranked[:count])


class _Footage:
    """Chooses a clip for every shot so the pictures follow what is being said.

    Each shot searches with its own sentence's picture description. A clip must share a word with what
    is said; parts of clips already downloaded are reused only when they match well; no part of a clip
    is shown twice; when nothing fits, the shot becomes a plain card instead of an unrelated clip.
    """

    def __init__(self, find: Finder, find_image: Finder | None = None):
        self.find = find
        self.find_image = find_image or (lambda *args: None)
        self.used: set[str] = set()  # clip files chosen in this video
        self.clips: list[Clip] = []  # for the credits
        self.shown: dict[str, float] = {}
        self.last: Clip | None = None

    def _remaining(self, clip: Clip) -> float:
        return (clip.seconds or 10.0) - self.shown[clip.path.name]

    def _reuse(self, words: set[str], length: float) -> tuple[Clip | None, int]:
        best, score = None, 0
        for clip in self.clips:
            if clip is self.last or self._remaining(clip) < length:
                continue
            overlap = len(clip.tags & words)
            if overlap > score:
                best, score = clip, overlap
        return best, score

    def _new(self, query: str, words: set[str], photo: bool = False) -> Clip | None:
        if not query.strip():
            return None
        clip = (self.find_image if photo else self.find)(query, words, self.used)
        if clip is not None:
            self.used.add(clip.path.name)
            self.clips.append(clip)
            self.shown[clip.path.name] = 0.0
        return clip

    def shot(
        self, start: float, end: float, query: str, fallback_query: str, words: set[str], named: bool | None = None,
    ) -> Shot:
        """A named thing ("Gatun Lake") is shown first as a real photo; a general scene as a stock clip."""
        length = end - start
        named = _names(query) if named is None else named
        old, score = self._reuse(words, length)
        clip = old if score >= 2 and not named else None
        if named:
            clip = clip or self._new(query, words, photo=True) or self._new(query, words)
        else:
            clip = clip or self._new(query, words) or self._new(query, words, photo=True)
        clip = clip or old or self._new(fallback_query, words)
        if clip is None and self.last is not None and self._remaining(self.last) >= length:
            clip = self.last  # nothing new fits: let the current clip run on rather than cut to a card
        if clip is None:
            return Shot(start, end, None)
        shot = Shot(start, end, clip.path, self.shown[clip.path.name])
        # a photo is shown once; a video clip's next part can be shown later
        self.shown[clip.path.name] = clip.seconds if clip.path.suffix.lower() in STILLS else self.shown[clip.path.name] + length
        self.last = clip
        return shot


def _window(items, start: float, end: float):
    """Shots or overlays overlapping [start, end), moved so the window starts at 0."""
    out = []
    for item in items:
        a, b = max(item.start, start), min(item.end, end)
        if b - a < 1 / tl.FPS:
            continue
        if isinstance(item, Shot):
            out.append(Shot(a - start, b - start, item.clip, item.offset + (a - item.start)))
        else:
            out.append(Overlay(a - start, b - start, item.text, item.style))
    return out


def _tile(shots: list[Shot]) -> list[Shot]:
    """Snap shot edges to whole frames so the pieces add up exactly."""
    edges = [tl.snap(s.start) for s in shots] + [tl.snap(shots[-1].end)]
    return [Shot(edges[i], edges[i + 1], s.clip, s.offset) for i, s in enumerate(shots) if edges[i + 1] > edges[i]]


def _speak(voice: Voice, text: str, path: Path, cache: Path | None) -> None:
    """Speak one sentence, reusing an earlier recording of the same words by the same voice."""
    if cache is None:
        voice.speak(text, path)
        return
    key = hashlib.sha1(f"{type(voice).__name__}|{getattr(voice, 'name', '')}|{text}".encode("utf-8")).hexdigest()
    saved = cache / f"{key}.wav"
    if not saved.exists():
        cache.mkdir(parents=True, exist_ok=True)
        voice.speak(text, path)
        shutil.copyfile(path, saved)
    else:
        shutil.copyfile(saved, path)


def render_package(
    out_dir: Path, script: Script, sources: list[Source], voice: Voice, find: Finder, llm_calls: int = 0,
    voice_cache: Path | None = None, find_image: Finder | None = None,
) -> list[Issue]:
    _clear_outputs(out_dir)
    work = out_dir / "work"
    work.mkdir(parents=True)

    # 1. Voice, one sentence at a time, so every cut and caption knows exactly where each sentence is
    texts = [tl.split_sentences(s.narration) for s in script.sections]
    paths: list[list[Path]] = []
    lengths: list[list[float]] = []
    for n, lines in enumerate(texts):
        paths.append([])
        lengths.append([])
        for j, line in enumerate(lines):
            path = work / f"s{n}_{j}.wav"
            _speak(voice, line, path, voice_cache)
            paths[-1].append(path)
            lengths[-1].append(wav_seconds(path))  # the real length, not the reported one
    narration = work / "narration.wav"
    join_wavs([p for ps in paths for p in ps], [g for gs in tl.gaps_after(lengths) for g in gs], narration)
    spoken, bounds = tl.layout(lengths, texts)
    bounds = [(tl.snap(a), tl.snap(b)) for a, b in bounds]

    # 2. Shots and on-screen text for the whole video
    footage = _Footage(find, find_image)
    shots: list[Shot] = []
    overlays = [Overlay(0.0, TITLE_SECONDS, script.title, "title")]
    for n, (section, (a, b)) in enumerate(zip(script.sections, bounds)):
        mine = [s for s in spoken if s.section == n]
        section_shots = []
        for x, y in tl.plan_shots(mine, a, b):
            # the sentences that start inside the shot, or the one still being spoken when it starts
            inside = [i for i, s in enumerate(mine) if x <= s.start < y] or [
                max((i for i, s in enumerate(mine) if s.start <= x), default=0)
            ]
            first = inside[0]
            if section.shots:
                described = section.shots[min(len(section.shots) - 1, first * len(section.shots) // len(mine))]
                named = described[:1].isupper() or _names(described)  # the AI writes general scenes in lower case
            else:
                described = _keywords(mine[first].text)
                named = _names(described)
            said = " ".join(mine[i].text for i in inside)
            shot = footage.shot(x, y, described, section.visual_query, _words(described) or _words(said), named)
            section_shots.append(shot)
            if shot.clip is None and section.heading.strip() and x >= a + TITLE_SECONDS:
                overlays.append(Overlay(x, y, section.heading, "card"))
        shots += section_shots
        if n > 0 and section.heading.strip():
            overlays.append(Overlay(a, a + TITLE_SECONDS, section.heading, "title"))
        for shot in section_shots:  # at most one number per shot, never over a title
            for s in mine:
                text = tl.callout(s.text)
                if text and shot.start <= s.start < shot.end and s.start >= a + TITLE_SECONDS:
                    overlays.append(Overlay(s.start, min(s.end, s.start + CALLOUT_SECONDS), text, "callout"))
                    break
    cues = tl.cues(spoken, 12)
    vertical_cues = tl.cues(spoken, 5)

    # 3. The long video, one section at a time, then joined
    parts = []
    for n, (a, b) in enumerate(bounds):
        part = work / f"section_{n}.mp4"
        render_window(narration, a, b, _tile(_window(shots, a, b)), _window(overlays, a, b), tl.srt(cues, a, b), part)
        parts.append(part)
    concat(parts, work / "video.mp4")
    shutil.move(work / "video.mp4", out_dir / "video.mp4")
    outputs = [{"file": "video.mp4", "role": "long"}]

    # 4. Shorts: whole sentences, 30-60 seconds, a hook card first and an end card last
    hook = script.thumbnail_text.strip() or script.title
    for span in tl.short_spans(spoken, bounds, script.shorts):
        name = f"short_{span.section}.mp4"
        speech = span.end - span.start
        short_shots = _tile(_window(shots, span.start, span.end) + [Shot(speech, speech + tl.END_CARD, None)])
        short_overlays = [
            Overlay(0.0, TITLE_SECONDS, hook, "title"),
            *[o for o in _window(overlays, span.start, span.end) if o.style == "callout" and o.start >= TITLE_SECONDS],
            Overlay(speech, speech + tl.END_CARD, END_CARD_TEXT, "card"),
        ]
        render_window(
            narration, span.start, span.end, short_shots, short_overlays,
            tl.srt(vertical_cues, span.start, span.end), work / name, vertical=True, tail=tl.END_CARD,
        )
        shutil.move(work / name, out_dir / name)
        outputs.append({"file": name, "role": "short", "starts_at_section": span.section})

    issues = [i for o in outputs for i in check_media(out_dir / o["file"])]
    write_package(out_dir, script, sources, footage.clips, issues, llm_calls, outputs)
    if not issues:
        shutil.rmtree(work)
    return issues
