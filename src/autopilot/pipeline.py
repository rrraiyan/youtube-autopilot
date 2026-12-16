import logging
import hashlib
import importlib
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import httpx

from autopilot import captions, relevance, scenes, timeline as tl
from autopilot.checks import ffmpeg_exe, check_claims, check_facts, check_limits, check_media, check_policy, check_similarity
from autopilot.llm import LLM
from autopilot.models import Clip, Issue, Reel, Script, Source
from autopilot.package import shots_json, slugify, write_package
from autopilot.render import STILLS, Overlay, Shot, concat, moves_file, render_window
from autopilot.reels import hook_note, write_reels
from autopilot.research import STOPWORDS, content_words as _words, fetch_sources, passages, research_plan
from autopilot.script import edit_script, plan_concept, write_script
from autopilot.voice import Voice, join_wavs, narrate, wav_seconds

# find(visual_query, words_of_the_section, clip_files_already_used) -> a new clip, or None
Finder = Callable[[str, set[str], set[str]], Clip | None]

HOLD_LONG, HOLD_REEL = 4.5, 3.0  # the longest one picture may stay on screen, in seconds (data scenes are animated and exempt)
MAX_USES = 2  # shots one picture may fill in a video; never two in a row
MAX_FALLBACKS = 5  # more shots than this that fall back to a picture already shown or from the bank are reported as an issue
BANK_MIN_QUERIES, BANK_MAX_QUERIES, BANK_MAX = 6, 10, 60
BANK_PADDING = ("history", "photo", "illustration", "museum", "ruins", "diagram")
BANK_CACHE_SECONDS = 7 * 24 * 3600
MAX_OVERSHOOT = 1.0  # a data scene may end this many seconds after its own length; a longer span is split
BEAT_COVER = 0.6  # a data scene needs at least this share of its length in the shots it takes over, else the beat is skipped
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
    for stale in (out_dir / "video.mp4", out_dir / "issues.json", out_dir / "metadata.json", out_dir / "shots.json", *out_dir.glob("short_*.mp4"), *out_dir.glob("reel_*.mp4"), *out_dir.glob("*.moves.json")):
        stale.unlink(missing_ok=True)


# shortcut: voicing and rendering are serialised (VoiceSlot keeps per-run state; Modal's Volume.reload fails while files are open), so the
# two branches overlap only their writing and picture search; upgrade by giving each branch its own voice slot and volume
_VOICE_LOCK = threading.Lock()
_RENDER_LOCK = threading.Lock()


def make_video(
    topic: str, urls: list[str], out_root: Path, cache_dir: Path, playbook: str,
    llm: LLM, voice: Voice, find: Finder, client: httpx.Client, find_image: Finder | None = None,
    writer: LLM | None = None, find_map: Finder | None = None, find_ai: Finder | None = None, music: Path | None = None,
    reels: bool = False, find_ai_reels: Finder | None = None,
    long_pacing: tl.Pacing = tl.LONG, reel_pacing: tl.Pacing = tl.REEL, concept: bool = False,
    reel_count: int | None = None,
) -> tuple[Path, list[Issue]]:
    out_dir = out_root / slugify(topic)
    _clear_outputs(out_dir)
    writer = writer or llm  # the model that writes and edits the script; None means the same one as the small checks

    questions = research_plan(topic, playbook, llm)
    sources = fetch_sources(topic, urls, cache_dir, client, questions)
    plan, beats = None, []
    if concept:  # fix the hook, the open question, three reveals and the data beats before writing
        try:
            plan, beats = plan_concept(topic, sources, playbook, writer, questions)
        except ValueError as e:  # a failed concept is not worth losing the video over: write without one
            logging.getLogger(__name__).warning("%s; writing the script without a concept", e)
    script = write_script(topic, sources, playbook, writer, questions, concept=plan, plan=beats)
    script = edit_script(script, passages(sources, questions), playbook, writer, sources)
    calls = lambda: llm.calls + (writer.calls if writer is not llm else 0)  # separate counters: no double counting
    # shortcut: compares only against packages still in out/, which is empty on every cloud run; real history arrives with Phase 3 storage
    issues = [
        *check_claims(script, sources),
        *check_similarity(script, _earlier_narrations(out_root, out_dir)),
        *check_limits(script),
    ]
    if not issues:  # the two AI reviews run only when the free checks found nothing
        issues = [*check_facts(script, llm), *check_policy(script, llm)]
    if issues:
        write_package(out_dir, script, sources, [], issues, calls())
        return out_dir, issues
    pool, future = ThreadPoolExecutor(max_workers=1), None
    if reels:  # one more writer call, only for a script that passed every check; it runs beside the long video's voice and pictures
        future = pool.submit(write_reels, script, playbook, writer, reel_count)
    try:
        return out_dir, render_package(
            out_dir, script, sources, voice, find, calls(), cache_dir / "voice", find_image, find_map=find_map, find_ai=find_ai, music=music,
            find_ai_reels=find_ai_reels, long_pacing=long_pacing, reel_pacing=reel_pacing,
            reels_future=future, count_calls=calls, cache_dir=cache_dir,
        )
    finally:
        pool.shutdown(wait=True)  # never leave the writer running against a deleted folder


def render_jobs(jobs: list[tuple[tuple, dict]]) -> None:
    """Run render_window(*args, **kwargs) for every job. Serial here; AUTOPILOT_RENDERER="module:function" swaps in
    another runner (the cloud one fans the jobs out to containers). The jobs are independent of each other."""
    runner = os.environ.get("AUTOPILOT_RENDERER")
    with _RENDER_LOCK:
        if runner:
            module, name = runner.split(":")
            getattr(importlib.import_module(module), name)(jobs)
        else:
            for args, kwargs in jobs:
                render_window(*args, **kwargs)


def load_package(folder: Path) -> tuple[Script, list[Source]]:
    """Read a saved package back, to render it again without new research or AI calls."""
    script = Script.from_dict(json.loads((folder / "script.json").read_text(encoding="utf-8")))
    sources = []
    for path in sorted((folder / "sources").glob("*.txt"), key=lambda p: int(p.stem)):
        url, _, text = path.read_text(encoding="utf-8").partition("\n\n")
        sources.append(Source(url, url, text))
    return script, sources


def _names(text: str) -> bool:
    """Whether a picture description names something specific ("Gatun Lake", "Panama").

    The AI writes general descriptions in lower case, so any capital marks a name. Key words taken from a
    sentence ("Engineers built…") may start with a capital that is not a name, so there the first word
    counts only when it is the only word.
    """
    words = re.findall(r"[A-Za-z]+", text)
    return any(w[0].isupper() for w in words[1:]) or (len(words) == 1 and words[0][0].isupper())


# words in almost every stock clip's tags, or about the camera rather than the subject: they never make a match alone
WEAK = frozenset(
    "aerial view shot close closeup footage drone timelapse scene background wide above overhead slow motion video "
    "image photo picture beautiful green blue red white black golden dark bright light water edge new old landscape "
    "nature".split()
)

PEOPLE = frozenset(
    "man woman men women person people boy girl child children king queen soldier sailor worker crowd face portrait "
    "scientist explorer legionary legion army troops troop warrior knight pharaoh emperor monk priest nun fisherman "
    "farmer merchant trader slave pilgrim astronaut pilot doctor nurse engineer miner crew family tribe villager "
    "citizen refugee families armies legionaries hands hand figure silhouette".split()
)


def _person(w: str) -> bool:
    return w in PEOPLE or w.removesuffix("s") in PEOPLE or w.removesuffix("es") in PEOPLE or w.removesuffix("men") + "man" in PEOPLE


def _ai_ok(described: str) -> bool:
    """Whether an AI picture may be made for a picture description: model-written (all lower case), no person word."""
    words = re.findall(r"[a-z]+", described)
    return bool(described.strip()) and described == described.lower() and not any(_person(w) for w in words)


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
    is shown twice, except in the last resort: when nothing fits, the shot never becomes a plain card.
    It gets an AI picture of the scene without people, else an earlier clip again (the best match first),
    and only a video with no clip at all yet gets a card.
    """

    def __init__(
        self, find: Finder, find_image: Finder | None = None, find_map: Finder | None = None, find_ai: Finder | None = None,
        bank: list[Clip] | None = None, vertical: bool = False,
    ):
        self.bank = list(bank or [])  # the topic's picture bank: where the last-resort pictures come from
        self.vertical = vertical
        self.uses: dict[str, int] = {}  # shots each picture has filled
        self.crops: dict[str, tuple | None] = {}  # the crop each picture had the first time
        self.find = find
        self.find_image = find_image or (lambda *args: None)
        self.find_map = find_map or (lambda *args: None)
        self.find_ai = find_ai or (lambda *args: None)
        self.used: set[str] = set()  # clip files chosen in this video
        self.clips: list[Clip] = []  # for the credits
        self.shown: dict[str, float] = {}
        self.last: Clip | None = None
        self.fallbacks = {"reused": 0, "any_earlier": 0, "card": 0}  # last-resort shots, by kind
        self.weak = False  # whether the latest shot was a last resort

    def _remaining(self, clip: Clip) -> float:
        return (clip.seconds or 10.0) - self.shown.get(clip.path.name, 0.0)

    def _is_last(self, clip: Clip) -> bool:
        return self.last is not None and self.last.path == clip.path

    def _may_show(self, clip: Clip) -> bool:
        """A picture is never shown right after itself, and at most MAX_USES times."""
        return not self._is_last(clip) and self.uses.get(clip.path.name, 0) < MAX_USES

    def _register(self, clip: Clip) -> None:
        if clip.path.name not in self.shown:
            self.clips.append(clip)  # credited once
        self.shown.setdefault(clip.path.name, 0.0)
        self.used.add(clip.path.name)

    # shortcut: a place word in a named description ("Pantheon Rome dome") must be in the picture's title or description words; local spellings ("Roma") and Commons categories don't count, so a right photo can be missed. Upgrade: add Commons categories or place aliases to the record words.
    @staticmethod
    def _fits(clip: Clip, words: set[str], names: set[str]) -> bool:
        """A picture fits when it has every name in the description and shares two of its strong words
        (one when there is only one), so a single common word like "river" no longer pulls in London."""
        strong = words - WEAK
        if not names <= clip.tags:
            return False
        return len(clip.tags & strong) >= min(2, len(strong)) if strong else bool(clip.tags & words)

    def _reuse(self, words: set[str], length: float, names: set[str], pool: list[Clip] | None = None) -> tuple[Clip | None, int]:
        best, score = None, 0
        for clip in self.clips if pool is None else pool:
            if not self._may_show(clip) or self._remaining(clip) < length or not self._fits(clip, words, names):
                continue
            overlap = len(clip.tags & words)
            if overlap > score:
                best, score = clip, overlap
        return best, score

    def _new(
        self, query: str, words: set[str], photo: bool = False, finder: Finder | None = None, names: set[str] = frozenset(),
    ) -> Clip | None:
        if not query.strip():
            return None
        clip = (finder or (self.find_image if photo else self.find))(query, (words - WEAK) or words, self.used)
        if clip is not None and finder is None and not self._fits(clip, words, names):
            return None  # the best the site had is about something else: better a map, AI picture or card
        if clip is not None and finder is not None and finder is self.find_ai and relevance.shows_text(query, clip.path):
            return None  # an AI picture with writing or a watermark in it is simply not used
        if clip is not None and not self._may_show(clip):
            return None  # a map that is on screen now, or already shown twice
        if clip is not None:
            self.used.add(clip.path.name)
            if clip.path.name not in self.shown:  # a map may come back; it is credited once
                self.clips.append(clip)
            self.shown[clip.path.name] = 0.0
        return clip

    def shot(
        self, start: float, end: float, query: str, fallback_query: str, words: set[str], named: bool | None = None,
        ai_ok: bool = False,
    ) -> Shot:
        """A map for "map: Egypt"; a named thing ("Gatun Lake") first as a real photo; a general scene as a stock clip,
        then, only when ai_ok, an AI illustration."""
        length = end - start
        named = _names(query) if named is None else named
        clip = None
        if query[:4].lower() == "map:":
            query = query[4:].strip()
            clip = map_clip = self._new(query, words, finder=self.find_map)
            named = True  # an unknown country is searched as a named photo
        else:
            map_clip = None
        names = _words(" ".join(w for w in re.findall(r"[A-Za-z']+", query) if w[0].isupper())) if named else set()
        old, score = (None, 0) if clip else self._reuse(words, length, names)
        clip = clip or (old if score >= 2 and not named else None)
        if named:
            clip = clip or self._new(query, words, photo=True, names=names) or self._new(query, words, names=names)
        else:
            clip = clip or self._new(query, words) or (ai_ok and self._new(query, words, finder=self.find_ai)) or None
            clip = clip or self._new(query, words, photo=True)
        clip = clip or old or self._new(fallback_query, words, names=names)
        if clip is None:
            clip = self._reuse(words, length, names, self.bank)[0]  # a bank picture that fits is better than an AI picture or a repeat
        self.weak = False
        offset = None
        if clip is None:
            clip = self._new_ai(query, words)  # a. an AI picture of the scene with the people words taken out
        if clip is None:
            clip, offset, kind = self._again(words, length)  # b, c. an earlier picture shown again
            self.weak = True
            self.fallbacks[kind] += 1
        if clip is None:  # d. the video has no picture at all yet
            return Shot(start, end, None)
        self._register(clip)
        what = "map" if clip is map_clip else "photo" if clip.path.suffix.lower() in STILLS else "video"
        crop = self._crop(clip, query) if what == "photo" else None
        shot = Shot(start, end, clip.path, self.shown[clip.path.name] if offset is None else offset, crop=crop, kind=what)
        # a photo's first showing uses it up (it comes back only as a last resort, cropped differently); a video clip's next part can be shown later
        self.shown[clip.path.name] = clip.seconds if clip.path.suffix.lower() in STILLS else shot.offset + length
        self.uses[clip.path.name] = self.uses.get(clip.path.name, 0) + 1
        self.last = clip
        return shot

    def _crop(self, clip: Clip, text: str):
        """The crop box of a photo: the part the picture check says shows `text` (else the centre, None). A second showing of the
        same photo gets another box than the first."""
        name = clip.path.name
        if name not in self.crops:
            self.crops[name] = relevance.focus(text, clip.path, self.vertical)
            return self.crops[name]
        return _another_crop(self.crops[name], self.vertical)

    def data(self, start: float, end: float, beat: dict, size: tuple[int, int], out: Path) -> Shot | None:
        """A data scene over a bank picture as one shot, or None when the beat cannot be drawn (the caller makes a normal shot)."""
        text = " ".join(str(beat.get(k, "")) for k in ("title", "type"))
        pool = [c for c in self.bank if c.path.suffix.lower() in STILLS and self._may_show(c)]
        back = max(pool, key=lambda c: (len(c.tags & _words(text)), self.uses.get(c.path.name, 0) == 0), default=None)
        try:
            made = scenes.render(beat, back.path if back else None, size, out)
        except Exception as e:  # a scene that cannot be drawn must not fail the video
            logging.getLogger(__name__).warning("data scene skipped: %s: %s", type(e).__name__, e)
            return None
        if back is not None and made == back.path or not Path(made).exists():
            return None  # the beat's data was unusable: scenes.render handed the picture back
        if back is not None:
            self._register(back)  # the darkened picture is on screen: credited, counted, and not repeated next
            self.uses[back.path.name] = self.uses.get(back.path.name, 0) + 1
            self.last = back
        return Shot(start, end, Path(made), 0.0, kind="data")

    def _new_ai(self, query: str, words: set[str]) -> Clip | None:
        """An AI picture for the description without person words, when at least two strong words are left."""
        strong = {w for w in words - WEAK if not _person(w)}
        if len(strong) < 2:
            return None
        kept = [t for t in re.findall(r"[a-z]+", query.lower()) if not _person(t)]
        return self._new(" ".join(kept) if len(_words(" ".join(kept)) - WEAK) >= 2 else " ".join(sorted(strong)), words, finder=self.find_ai)

    def _again(self, words: set[str], length: float) -> tuple[Clip | None, float | None, str]:
        """A picture shown again, from the topic bank (earlier clips when there is no bank): never the one on screen just before,
        never one already shown twice; one that matches the words first, then one not shown yet. A video continues at its unshown
        part when that is long enough, else restarts from 0."""
        pool = [c for c in (self.bank or self.clips) if self._may_show(c)]
        if not pool:
            return None, None, "card"
        best = max(pool, key=lambda c: (bool(c.tags & words), self.uses.get(c.path.name, 0) == 0, len(c.tags & words), self._remaining(c)))
        return best, (self.shown.get(best.path.name, 0.0) if self._remaining(best) >= length else 0.0), "reused" if best.tags & words else "any_earlier"


def _iou(a: tuple, b: tuple) -> float:
    w = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return w * h / (a[2] * a[3] + b[2] * b[3] - w * h)


CROPS_WIDE = ((0.0, 0.0, 0.8, 0.8), (0.2, 0.0, 0.8, 0.8), (0.0, 0.2, 0.8, 0.8), (0.2, 0.2, 0.8, 0.8))
CROPS_TALL = ((0.0, 0.0, 0.5, 1.0), (0.5, 0.0, 0.5, 1.0), (0.25, 0.0, 0.5, 1.0))  # for a vertical video: left, right, middle of a wide picture


def _another_crop(first: tuple | None, vertical: bool) -> tuple:
    """The crop box that overlaps `first` (None: the whole picture) least, so a picture shown again looks different."""
    seen = first or (0.0, 0.0, 1.0, 1.0)
    return min(CROPS_TALL if vertical else CROPS_WIDE, key=lambda box: _iou(box, seen))


def bank_queries(topic: str, script: Script | None = None) -> list[str]:
    """6 to 10 broad searches for a topic: the topic, then the script's section visual queries and headings, padded with generic angles."""
    seen, queries = set(), []
    candidates = [topic, *((s.visual_query for s in script.sections) if script else ()), *((s.heading for s in script.sections) if script else ())]
    for q in candidates:
        q = " ".join(q.split())
        if q and q.lower() not in seen and not q.lower().startswith("map:"):
            seen.add(q.lower())
            queries.append(q)
    for extra in BANK_PADDING:
        if len(queries) >= BANK_MIN_QUERIES:
            break
        queries.append(f"{topic} {extra}")
    return queries[:BANK_MAX_QUERIES]


def _bank_file(cache_dir: Path, queries: list[str], sources: tuple[str, ...] = ()) -> Path:
    """One file per set of searches and picture sources: another profile (other sources) never reuses this bank."""
    return cache_dir / f"bank_{hashlib.sha1(chr(10).join([*queries, '|', *sources]).encode('utf-8')).hexdigest()}.json"


def build_bank(topic: str, script: Script | None, find_image: Finder | None, cache_dir: Path | None = None) -> list[Clip]:
    """The topic's picture bank: up to BANK_MAX photos from broad searches (the picture sources and picture check of find_image),
    taken round by round so every search contributes. Saved under cache_dir so a re-render makes no searches; [] without a finder."""
    if find_image is None:
        return []
    queries = bank_queries(topic, script)
    saved = _bank_file(cache_dir, queries, tuple(getattr(find_image, "sources", ()))) if cache_dir else None  # image_finder names its sources
    if saved is not None and saved.exists() and time.time() - saved.stat().st_mtime < BANK_CACHE_SECONDS:
        try:
            bank = [Clip(Path(c["path"]), c["page_url"], c["author"], c["seconds"], frozenset(c["tags"])) for c in json.loads(saved.read_text(encoding="utf-8"))]
            if bank and all(c.path.exists() for c in bank):
                return bank
        except (OSError, ValueError, KeyError, TypeError):
            pass  # unreadable or stale: search again
    bank: list[Clip] = []
    used: set[str] = set()
    open_queries = list(queries)
    for _ in range(BANK_MAX):  # rounds: ends at BANK_MAX pictures or when every search is dry
        for q in list(open_queries):
            if len(bank) >= BANK_MAX:
                break
            try:
                clip = find_image(q, _words(q), used)
            except Exception as e:  # one failed search must not lose the bank
                logging.getLogger(__name__).warning("bank search %r failed: %s: %s", q, type(e).__name__, e)
                clip = None
            if clip is None:
                open_queries.remove(q)  # nothing more from this search
                continue
            used.add(clip.path.name)
            bank.append(clip)
        if not open_queries or len(bank) >= BANK_MAX:
            break
    if saved is not None and bank:
        saved.parent.mkdir(parents=True, exist_ok=True)
        part = saved.with_name(saved.name + f".{threading.get_ident()}.part")
        part.write_text(json.dumps([
            {"path": str(c.path), "page_url": c.page_url, "author": c.author, "seconds": c.seconds, "tags": sorted(c.tags)} for c in bank
        ]), encoding="utf-8")
        part.replace(saved)
    return bank


def cap_spans(spans: list[tuple[float, float]], cap: float) -> list[tuple[float, float]]:
    """Cut every span longer than `cap` seconds into equal pieces that are at most `cap` (less one frame, for snapping)."""
    out = []
    for a, b in spans:
        pieces = max(1, math.ceil((b - a) / (cap - 1 / tl.FPS)))
        out += [(tl.snap(a + (b - a) * k / pieces), tl.snap(a + (b - a) * (k + 1) / pieces)) for k in range(pieces)]
    return [(a, b) for a, b in out if b > a]


def beat_slots(slots: int, beats: int) -> list[int]:
    """The slot each beat starts at: spread evenly, never slot 0 (the heading or hook text sits there), so a beat with no slot after 0 is dropped."""
    if slots < 2:
        return []
    return sorted({max(1, min(slots - 1, int((j + 1) * slots / (beats + 1)))) for j in range(beats)})


def shots_for(
    footage: "_Footage", spans: list[tuple[float, float]], beats: list[dict], size: tuple[int, int], folder: Path, tag: str,
    picture: Callable[[float, float], Shot], hold: float,
) -> list[Shot]:
    """The shots of one section or reel: `spans` cut so no picture is held longer than `hold`, each beat's data scene taking
    the slot it starts at and the following slots until it is covered. A beat that cannot be drawn leaves a normal picture shot."""
    spans = cap_spans(spans, hold)  # a new list: shots_for may split a span in it
    slots = beat_slots(len(spans), len(beats)) if beats else []
    shots, i, b = [], 0, 0
    while i < len(spans):
        while b < len(slots) and slots[b] < i:
            b += 1  # an earlier scene already covered this slot
        if b < len(slots) and slots[b] == i:
            beat, start, j = beats[b], spans[i][0], i
            try:
                need = scenes.duration(beat)
            except (KeyError, TypeError, ValueError):
                need = None  # a beat the scene code cannot read
            if need:  # the span end nearest to the scene's own length, so it is not stretched over a frozen last frame
                for k in range(i, len(spans)):
                    if abs(spans[k][1] - start - need) < abs(spans[j][1] - start - need):
                        j = k
                    if spans[k][1] - start >= need:
                        break
            end = spans[j][1]
            cut = tl.snap(start + need) if need and end - start - need > MAX_OVERSHOOT else None
            if cut is not None and cut <= spans[j][0]:
                cut = None
            shot = None
            if need and (cut or end) - start >= BEAT_COVER * need:
                shot = footage.data(start, cut or end, beat, size, folder / f"{tag}_beat{b}.mp4")
            if shot is not None and cut is not None:
                spans[j:j + 1] = [(spans[j][0], cut), (cut, end)]  # the rest of that span becomes a normal picture shot
            b += 1
            if shot is not None:
                shots.append(shot)
                i = j + 1
                continue
        shots.append(picture(*spans[i]))
        i += 1
    return shots


def _without_data(shots: list[Shot]) -> list[Shot]:
    """The shots with every data scene replaced by the picture of the nearest other shot (the one before first); a plain background when there is none."""
    plain = [i for i, s in enumerate(shots) if s.kind != "data" and s.clip is not None]
    out = []
    for i, s in enumerate(shots):
        if s.kind == "data" and plain:
            n = shots[min(plain, key=lambda k: (abs(k - i), k > i))]
            s = replace(s, clip=n.clip, offset=n.offset, crop=n.crop, kind=n.kind, description=n.description)
        elif s.kind == "data":
            s = replace(s, clip=None, offset=0.0, kind="")
        out.append(s)
    return out


def _move_out(src: Path, name: str, dst: Path) -> None:
    """Move a finished video, and the camera moves saved beside it, into the package."""
    shutil.move(src / name, dst / name)
    moves = moves_file(src / name)
    if moves.exists():
        shutil.move(moves, moves_file(dst / name))


def _window(items, start: float, end: float):
    """Shots or overlays overlapping [start, end), moved so the window starts at 0."""
    out = []
    for item in items:
        a, b = max(item.start, start), min(item.end, end)
        if b - a < 1 / tl.FPS:
            continue
        if isinstance(item, Shot):
            out.append(replace(item, start=a - start, end=b - start, offset=item.offset + (a - item.start)))
        else:
            out.append(Overlay(a - start, b - start, item.text, item.style))
    return out


def _tile(shots: list[Shot]) -> list[Shot]:
    """Snap shot edges to whole frames so the pieces add up exactly."""
    edges = [tl.snap(s.start) for s in shots] + [tl.snap(shots[-1].end)]
    return [replace(s, start=edges[i], end=edges[i + 1]) for i, s in enumerate(shots) if edges[i + 1] > edges[i]]


MUSIC_TYPES = (".mp3", ".wav", ".m4a", ".ogg")
MUSIC_UNDER_VOICE_DB = 16
DUCK_THRESHOLD, DUCK_RATIO = 0.02, 6  # sidechain: the music drops while the voice is above this level


def music_track(folder: Path, seed: str) -> Path | None:
    """One track from the folder, the same one for the same seed (so a re-render keeps it); None when there is none."""
    tracks = sorted(p for p in folder.glob("*") if p.suffix.lower() in MUSIC_TYPES) if folder.is_dir() else []
    return tracks[int(hashlib.sha1(seed.encode("utf-8")).hexdigest(), 16) % len(tracks)] if tracks else None


def _mean_volume(path: Path) -> float:
    err = subprocess.run(
        [ffmpeg_exe(), "-nostdin", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    return float(re.search(r"mean_volume: (-?[\d.]+) dB", err).group(1))  # digital silence reads -91 dB


def mix_music(narration: Path, track: Path, out: Path) -> None:
    """The narration with a looped track under it, faded in and out and ducked while the voice speaks.

    The track sits MUSIC_UNDER_VOICE_DB below the voice (measured) and is pushed further down by a sidechain
    compressor keyed on the voice, then rises again in the pauses. The voice goes through unchanged (amix with
    normalize=0), so its level never drops.
    """
    seconds = wav_seconds(narration)
    gain = _mean_volume(narration) - MUSIC_UNDER_VOICE_DB - _mean_volume(track)
    graph = (
        "[0:a]asplit=2[voice][key];"
        f"[1:a]volume={gain:.2f}dB,afade=t=in:d=2,afade=t=out:st={max(0.0, seconds - 3):.3f}:d=3[m];"
        f"[m][key]sidechaincompress=threshold={DUCK_THRESHOLD}:ratio={DUCK_RATIO}:attack=40:release=700:makeup=1[ducked];"
        "[voice][ducked]amix=inputs=2:duration=first:normalize=0"
    )
    r = subprocess.run(
        [ffmpeg_exe(), "-y", "-nostdin", "-hide_banner", "-i", str(narration), "-stream_loop", "-1", "-i", str(track),
         "-filter_complex", graph, "-t", f"{seconds:.3f}", "-ar", "24000", "-ac", "1", str(out)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-300:]}")


LOUDNESS_TARGET = "I=-14:TP=-1.5:LRA=11"  # the level YouTube plays at: -14 LUFS integrated, -1.5 dBTP true peak
LOUDNESS_RATE = 48000


def normalize_loudness(narration: Path, out: Path) -> None:
    """Two passes of ffmpeg loudnorm: measure the file, then apply exactly the gain (linear) that lands it on the target, at 48 kHz."""
    run = lambda *args: subprocess.run(
        [ffmpeg_exe(), "-y", "-nostdin", "-hide_banner", "-i", str(narration), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    first = run("-af", f"loudnorm={LOUDNESS_TARGET}:print_format=json", "-f", "null", "-")
    found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", first.stderr)
    if first.returncode != 0 or not found:
        raise RuntimeError(f"ffmpeg failed: {first.stderr[-300:]}")
    m = json.loads(found.group(0))
    measured = ":".join(f"measured_{k}={m['input_' + v]}" for k, v in (("I", "i"), ("TP", "tp"), ("LRA", "lra"), ("thresh", "thresh")))
    second = run("-af", f"loudnorm={LOUDNESS_TARGET}:{measured}:offset={m['target_offset']}:linear=true,alimiter=limit=0.82:level=disabled",
                 "-ar", str(LOUDNESS_RATE), "-ac", "1", str(out))
    if second.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {second.stderr[-300:]}")


def measure_loudness(path: Path) -> tuple[float, float]:
    """(integrated LUFS, true peak dBTP) of an audio file, from ffmpeg's ebur128 summary."""
    err = subprocess.run(
        [ffmpeg_exe(), "-nostdin", "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    ).stderr
    summary = err[err.rindex("Summary:"):]
    return float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary).group(1)), float(re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary).group(1))


def _finish_audio(narration: Path, work: Path, music: Path | None, tag: str = "") -> tuple[Path, str | None]:
    """The narration with music under it (if there is a track) and at YouTube's loudness. A failed step is skipped, never fatal."""
    used = None
    if music is not None:
        try:
            mix_music(narration, music, work / f"{tag}mixed.wav")
            narration, used = work / f"{tag}mixed.wav", music.name
        except Exception as e:  # a broken track must not fail the run: the video goes out without music
            print(f"Music skipped: {type(e).__name__}")
    try:
        normalize_loudness(narration, work / f"{tag}level.wav")
        narration = work / f"{tag}level.wav"
    except Exception as e:  # a failed level pass must not fail the run
        print(f"Loudness skipped: {type(e).__name__}")
    return narration, used


@dataclass
class MadeReels:
    outputs: list[dict]
    clips: list[Clip]
    fallbacks: dict
    calls: int  # TTS requests the reels used
    engine: str = ""
    voice: str = ""
    issues: list[Issue] = field(default_factory=list)  # sentences the reels' recording lacks
    shots: dict = field(default_factory=dict)  # reel file name -> its shots, for shots.json


CLIFFHANGER_SECONDS = 2.0


def _reel_shot(footage: "_Footage", reel: Reel, mine: list, x: float, y: float) -> Shot:
    """One picture for [x, y) of a reel, chosen like the long video's: from the picture description of the sentence being said."""
    inside = [i for i, s in enumerate(mine) if x <= s.start < y] or [max((i for i, s in enumerate(mine) if s.start <= x), default=0)]
    first = inside[0]
    if reel.shots:
        described = reel.shots[min(len(reel.shots) - 1, first * len(reel.shots) // len(mine))]
        named = described[:1].isupper() or _names(described)
    else:
        described = _keywords(mine[first].text)
        named = _names(described)
    said = " ".join(mine[i].text for i in inside)
    return footage.shot(x, y, described, reel.title, _words(described) or _words(said), named, bool(reel.shots) and _ai_ok(described))


def _check(stop: threading.Event | None) -> None:
    if stop is not None and stop.is_set():
        raise RuntimeError("the long video failed; the reels branch stopped")


def _render_reels(
    reels: list[Reel], work: Path, out_dir: Path, voice: Voice, voice_cache: Path | None, find: Finder,
    find_image: Finder | None, find_map: Finder | None, find_ai: Finder | None, music: Path | None, pacing: tl.Pacing,
    stop: threading.Event | None = None, bank: list[Clip] | None = None,
) -> MadeReels:
    """Every reel as its own 9:16 video. All reels are voiced together (one TTS call per voice engine), then split by sentence."""
    folder = work / "reels"
    folder.mkdir(exist_ok=True)
    texts = [tl.split_sentences(r.spoken()) for r in reels]
    _check(stop)
    with _VOICE_LOCK:
        narrated = narrate(voice, texts, folder, voice_cache)  # the voice slot puts a blank line between reels: a clear pause
    narration = folder / "narration.wav"
    voice_issues = [Issue("media", m) for m in narrated.issues]
    join_wavs([p for ps in narrated.paths for p in ps], [g for gs in tl.gaps_after(narrated.lengths) for g in gs], narration)
    narration, _ = _finish_audio(narration, folder, music)
    spoken, bounds = tl.layout(narrated.lengths, texts, narrated.words)
    bounds = [(tl.snap(a), tl.snap(b)) for a, b in bounds]
    footage = _Footage(find, find_image, find_map, find_ai, bank, vertical=True)
    outputs, jobs, shot_log = [], [], {}
    for n, (reel, (a, b)) in enumerate(zip(reels, bounds)):
        mine = [s for s in spoken if s.section == n]
        picked = shots_for(
            footage, tl.plan_shots(mine, a, b, pacing), reel.beats, (1080, 1920), folder / "scenes", f"reel{n}",
            lambda x, y: _reel_shot(footage, reel, mine, x, y), HOLD_REEL,
        )
        shots = _tile(_window(picked, a, b))
        length = b - a
        overlays = [
            Overlay(0.0, shots[0].end, reel.hook, "title"),  # the hook over the first picture
            Overlay(0.0, length, reel.label(), "label"),
            Overlay(max(0.0, length - CLIFFHANGER_SECONDS), length, reel.cliffhanger, "card"),
        ]
        name = f"reel_{n + 1}.mp4"
        shot_log[name] = shots_json(shots)
        jobs.append(((narration, a, b, shots, overlays, captions.karaoke_ass(spoken, a, b, vertical=True), folder / name), {"vertical": True}))
        outputs.append({"file": name, "role": "reel", "part": reel.part, "of": reel.of})
    _check(stop)
    render_jobs(jobs)
    _check(stop)
    for o in outputs:
        _move_out(folder, o["file"], out_dir)
    return MadeReels(outputs, footage.clips, footage.fallbacks, narrated.calls, narrated.engine, narrated.voice, voice_issues, shot_log)


def render_package(
    out_dir: Path, script: Script, sources: list[Source], voice: Voice, find: Finder, llm_calls: int = 0,
    voice_cache: Path | None = None, find_image: Finder | None = None,
    find_map: Finder | None = None, find_ai: Finder | None = None, music: Path | None = None,
    find_ai_reels: Finder | None = None, long_pacing: tl.Pacing = tl.LONG, reel_pacing: tl.Pacing = tl.REEL,
    reels_failed: str = "", reels_future: Future | None = None, count_calls: Callable[[], int] | None = None,
    cache_dir: Path | None = None,
) -> list[Issue]:
    _clear_outputs(out_dir)
    relevance.reset_stats()
    work = out_dir / "work"
    work.mkdir(parents=True)
    bank = build_bank(script.topic, script, find_image, cache_dir)  # before any shot is chosen; the reels use it too
    branch_seconds = [0.0]
    stop, long_voiced = threading.Event(), threading.Event()
    failure = [reels_failed]

    def reels_branch() -> "MadeReels | None":
        """Write (if still waiting), voice, picture and render the reels. Never raises: None means the Shorts fallback."""
        started = time.monotonic()
        try:
            if reels_future is not None:
                try:
                    script.reels = reels_future.result()
                except Exception as e:
                    print(f"Reels skipped, Shorts will be cut from the long video: {type(e).__name__}: {e}")
                    script.reels, failure[0] = [], f"{type(e).__name__}: {e}"
            if not script.reels:
                return None
            long_voiced.wait()  # the long video gets the voice first: if the quota runs out, the reels fall back, not the long video
            _check(stop)
            # a shared find_ai is then used from two threads (its limit can be exceeded by one); __main__ always passes separate finders
            return _render_reels(script.reels, work, out_dir, voice, voice_cache, find, find_image, find_map, find_ai_reels or find_ai, music, reel_pacing, stop, bank)
        except BaseException as e:  # voice, pictures or ffmpeg failed: a run never ends without vertical videos
            print(f"Reels failed, cutting Shorts from the long video instead: {type(e).__name__}: {e}")
            for stale in out_dir.glob("reel_*.mp4"):
                stale.unlink(missing_ok=True)
            return None
        finally:
            branch_seconds[0] = time.monotonic() - started

    pool = ThreadPoolExecutor(max_workers=1) if reels_future is not None or script.reels else None
    branch = pool.submit(reels_branch) if pool else None
    started = time.monotonic()
    try:
        # 1. Voice: a profile's voice slot voices big chunks and finds each sentence by listening again (align.py);
        # a plain voice speaks one sentence at a time. Either way every cut and caption knows where each sentence is
        texts = [tl.split_sentences(s.narration) for s in script.sections]
        with _VOICE_LOCK:
            narrated = narrate(voice, texts, work, voice_cache)
        long_voiced.set()
        lengths = narrated.lengths
        voice_issues = [Issue("media", m) for m in narrated.issues]  # sentences the recording lacks
        narration = work / "narration.wav"
        join_wavs([p for ps in narrated.paths for p in ps], [g for gs in tl.gaps_after(lengths) for g in gs], narration)
        narration, used_music = _finish_audio(narration, work, music)
        spoken, bounds = tl.layout(lengths, texts, narrated.words)
        bounds = [(tl.snap(a), tl.snap(b)) for a, b in bounds]

        # 2. Shots and on-screen text for the whole video
        footage = _Footage(find, find_image, find_map, find_ai, bank)
        shots: list[Shot] = []
        overlays = [Overlay(0.0, TITLE_SECONDS, script.title, "title")]
        for n, (section, (a, b)) in enumerate(zip(script.sections, bounds)):
            mine = [s for s in spoken if s.section == n]

            def picture(x: float, y: float) -> Shot:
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
                ai_ok = bool(section.shots) and _ai_ok(described)  # only the model's own lower-case scene descriptions
                said = " ".join(mine[i].text for i in inside)
                shot = footage.shot(x, y, described, section.visual_query, _words(described) or _words(said), named, ai_ok)
                if footage.weak and section.heading.strip() and x >= a + TITLE_SECONDS:  # the heading as text over the picture
                    overlays.append(Overlay(x, y, section.heading, "title"))
                return shot

            section_shots = shots_for(footage, tl.plan_shots(mine, a, b, long_pacing), section.beats, (1920, 1080), work / "scenes", f"s{n}", picture, HOLD_LONG)
            shots += section_shots
            if n > 0 and section.heading.strip():
                overlays.append(Overlay(a, a + TITLE_SECONDS, section.heading, "title"))
            for shot in section_shots:  # at most one number per shot, never over a title or a data scene
                if shot.kind == "data":
                    continue
                for s in mine:
                    text = tl.callout(s.text)
                    if text and shot.start <= s.start < shot.end and s.start >= a + TITLE_SECONDS:
                        overlays.append(Overlay(s.start, min(s.end, s.start + CALLOUT_SECONDS), text, "callout"))
                        break

        # 3. The long video, one section at a time, then joined
        parts, jobs = [], []
        for n, (a, b) in enumerate(bounds):
            part = work / f"section_{n}.mp4"
            jobs.append(((narration, a, b, _tile(_window(shots, a, b)), _window(overlays, a, b), captions.karaoke_ass(spoken, a, b), part), {}))
            parts.append(part)
        render_jobs(jobs)
        concat(parts, work / "video.mp4")
        moves = [m for part in parts if moves_file(part).exists() for m in json.loads(moves_file(part).read_text(encoding="utf-8"))]
        if len(moves) == len(_tile(shots)):  # the sections' camera moves, in order, for the whole video's pan check
            moves_file(work / "video.mp4").write_text(json.dumps(moves), encoding="utf-8")
        _move_out(work, "video.mp4", out_dir)
        outputs = [{"file": "video.mp4", "role": "long"}]
        shot_log = {"video.mp4": shots_json(_tile(shots))}
    except BaseException:
        stop.set()
        long_voiced.set()
        if pool:
            pool.shutdown(wait=True)  # no thread keeps running against a deleted folder
        raise
    long_seconds = time.monotonic() - started

    # 4. Vertical videos: standalone reels when the script has them, else Shorts cut out of the long video
    clips, fallbacks, reel_meta, voice_info = list(footage.clips), dict(footage.fallbacks), None, narrated.info()
    waiting = time.monotonic()
    made = branch.result() if branch else None
    if pool:
        pool.shutdown()
        print(f"Long video: {long_seconds:.0f} s; reels branch: {branch_seconds[0]:.0f} s; waited for reels: {time.monotonic() - waiting:.0f} s")
    if script.reels:
        if made:
            outputs += made.outputs
            clips += [c for c in made.clips if c.path not in {k.path for k in clips}]
            fallbacks = {k: fallbacks[k] + made.fallbacks[k] for k in fallbacks}
            voice_info["reel_calls"] = made.calls
            voice_info["reel_engine"], voice_info["reel_voice"] = made.engine, made.voice
            voice_issues += made.issues
            shot_log.update(made.shots)
            reel_meta = {"made": [
                {"file": o["file"], "title": r.title, "hook": r.hook, "hook_variants": r.hook_variants,
                 "cliffhanger": r.cliffhanger, "hook_check": hook_note(r)}
                for o, r in zip(made.outputs, script.reels)
            ]}
        else:
            reel_meta = {"fallback": "reels could not be made; Shorts were cut from the long video"}
    else:
        why = f"reels could not be written ({failure[0]})" if failure[0] else "the script has no reels"
        reel_meta = {"fallback": f"{why}; Shorts were cut from the long video"}
    if not any(o["role"] == "reel" for o in outputs):
        hook = script.thumbnail_text.strip() or script.title
        starts: dict[int, int] = {}
        short_jobs, short_files = [], []
        portrait = _without_data(shots)  # a 16:9 chart centre-cropped to 9:16 loses most of the chart
        for span in tl.short_spans(spoken, bounds, script.shorts):
            starts[span.section] = starts.get(span.section, 0) + 1
            suffix = "" if starts[span.section] == 1 else f"_{chr(96 + starts[span.section])}"  # a second Short in a section: _b
            name = f"short_{span.section}{suffix}.mp4"
            speech = span.end - span.start
            inside = _window(portrait, span.start, span.end)
            closing = inside[-1]  # the end text sits over the last picture running on
            short_shots = _tile(inside + [replace(closing, start=speech, end=speech + tl.END_CARD, offset=closing.offset + closing.end - closing.start)])
            shot_log[name] = shots_json(short_shots, speech)
            short_overlays = [
                Overlay(0.0, TITLE_SECONDS, span.hook or hook, "title"),
                *[o for o in _window(overlays, span.start, span.end) if o.style == "callout" and o.start >= TITLE_SECONDS],
                Overlay(speech, speech + tl.END_CARD, END_CARD_TEXT, "card"),
            ]
            short_jobs.append(((
                narration, span.start, span.end, short_shots, short_overlays,
                captions.karaoke_ass(spoken, span.start, span.end, vertical=True), work / name,
            ), {"vertical": True, "tail": tl.END_CARD}))
            short_files.append(name)
            outputs.append({"file": name, "role": "short", "starts_at_section": span.section})
        render_jobs(short_jobs)
        for name in short_files:
            _move_out(work, name, out_dir)

    issues = [*voice_issues, *(i for o in outputs for i in check_media(out_dir / o["file"]))]
    defects = list(issues)  # a plain-card note alone leaves nothing to inspect in the work folder
    if fallbacks["card"]:
        cards = fallbacks["card"]
        issues.append(Issue("media", f"{cards} shot(s) are plain cards: no fitting picture was left"))
    fell_back = fallbacks["reused"] + fallbacks["any_earlier"]
    if fell_back > MAX_FALLBACKS:
        issues.append(Issue("media", f"{fell_back} shots fell back to a picture from the topic bank (at most {MAX_FALLBACKS} is fine): the searches found too few fitting pictures"))
    write_package(
        out_dir, script, sources, clips, issues, count_calls() if count_calls else llm_calls, outputs, used_music, fallbacks, {**relevance.STATS, **relevance.status()},
        voice=voice_info, extra={"reels": reel_meta}, shots=shot_log,
    )
    if not defects:
        shutil.rmtree(work)
    return issues
