import logging
import hashlib
import importlib
import inspect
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

from autopilot import calllog, captions, relevance, scenes, timeline as tl
from autopilot.checks import ffmpeg_exe, trim_joined_quotes, check_claims, check_facts, check_limits, check_media, check_policy, check_similarity
from autopilot.footage import shape_rank
from autopilot.judge import GOOD, WEAK as WEAK_SCORE, PictureJudge, direct_pictures, set_picture_rules
from autopilot.llm import LLM
from autopilot.models import Clip, Issue, Reel, Script, Source
from autopilot.package import shots_json, slugify, write_package
from autopilot.render import STILLS, Overlay, Shot, concat, moves_file, render_window
from autopilot.reels import hook_note, write_reels
from autopilot.research import STOPWORDS, content_words as _words, fetch_sources, passages, research_plan
from autopilot.script import edit_script, plan_concept, repair_facts, write_script
from autopilot.voice import Voice, join_wavs, narrate, wav_seconds

# find(visual_query, words_of_the_section, clip_files_already_used) -> a new clip, or None
Finder = Callable[[str, set[str], set[str]], Clip | None]

MIN_PHRASE_SHOT = 1.6  # a phrase said faster than this shares the picture of the phrase before it
HOLD_LONG, HOLD_REEL = 4.5, 3.0  # the longest one picture may stay on screen, in seconds (data scenes are animated and exempt)
MAX_USES = 2  # shots one picture may fill in a video; never two in a row
MAX_FALLBACKS = 5  # more shots than this that fall back to a picture already shown or from the bank are reported as an issue
BANK_MIN_QUERIES, BANK_MAX_QUERIES, BANK_MAX = 6, 10, 60
BANK_PADDING = ("photo", "close-up", "aerial view", "people", "illustration", "diagram")  # neutral; a profile sets its own (configure_channel)
_NEUTRAL_PADDING = BANK_PADDING
BANK_CACHE_SECONDS = 7 * 24 * 3600
BANK_TRIES = 6  # bank pictures looked at, best first, for the picture check before the bank is given up on
CANDIDATES = 4  # fresh pictures offered to the judge when it has sent one back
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
    for stale in (out_dir / "video.mp4", out_dir / "issues.json", out_dir / "metadata.json", out_dir / "shots.json", out_dir / "credits.txt", out_dir / "pictures.json", out_dir / "model_calls.json", *out_dir.glob("short_*.mp4"), *out_dir.glob("reel_*.mp4"), *out_dir.glob("*.moves.json")):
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
    reel_count: int | None = None, text_overlays: bool = True, judge: PictureJudge | None = None, director: bool = False,
) -> tuple[Path, list[Issue]]:
    out_dir = out_root / slugify(topic)
    _clear_outputs(out_dir)
    writer = writer or llm  # the model that writes and edits the script; None means the same one as the small checks

    calllog.step("Research: planning the questions")
    questions = research_plan(topic, playbook, llm)
    calllog.step("Research: reading the sources")
    sources = fetch_sources(topic, urls, cache_dir, client, questions)
    print(f"Sources: {len(sources)}")
    plan, beats = None, []
    if concept:  # fix the hook, the open question, three reveals and the data beats before writing
        calllog.step("Script: planning the concept (writer model)")
        try:
            plan, beats = plan_concept(topic, sources, playbook, writer, questions)
        except ValueError as e:  # a failed concept is not worth losing the video over: write without one
            logging.getLogger(__name__).warning("%s; writing the script without a concept", e)
            calllog.degrade("concept", f"the concept plan failed ({e}); the script is written without a concept")
    calllog.step("Script: writing (writer model)")
    script = write_script(topic, sources, playbook, writer, questions, concept=plan, plan=beats)
    calllog.step("Script: edit pass (writer model)")
    script = edit_script(script, passages(sources, questions), playbook, writer, sources)
    calllog.step("Script: checking claims, similarity, limits, facts and policy")
    trim_joined_quotes(script, sources)
    # shortcut: with providers.build_models the cheap and writer chains share models, so a shared model's calls count twice here (metadata only)
    calls = lambda: llm.calls + (writer.calls if writer is not llm else 0)
    # shortcut: compares only against packages still in out/, which is empty on every cloud run; real history arrives with Phase 3 storage
    issues = [
        *check_claims(script, sources),
        *check_similarity(script, _earlier_narrations(out_root, out_dir)),
        *check_limits(script),
    ]
    if not issues:  # the two AI reviews run only when the free checks found nothing
        issues = [*check_facts(script, llm), *check_policy(script, llm)]
        if issues and all(i.check == "facts" for i in issues):  # one repair by the writer, then every check again
            print(f"Fact review found {len(issues)} problem(s); the writer repairs them once")
            script = repair_facts(script, [i.detail for i in issues], passages(sources, questions), writer, sources)
            trim_joined_quotes(script, sources)
            issues = [*check_claims(script, sources), *check_similarity(script, _earlier_narrations(out_root, out_dir)),
                      *check_limits(script)]
            if not issues:
                issues = [*check_facts(script, llm), *check_policy(script, llm)]
    if issues:
        write_package(out_dir, script, sources, [], issues, calls())
        return out_dir, issues
    write_package(out_dir, script, sources, [], [], calls())  # saved now: a voice or render failure later keeps the checked script
    print("Checked script saved: re-render it with --from-package if a later step fails")
    avoid: dict[str, list[str]] = {}  # picture description -> things its words could wrongly bring up
    if director:  # one cheap-model call: better picture descriptions for the long video
        calllog.step("Pictures: the director describes a picture for every spoken phrase")
        directed, total = _direct_sections(script, llm, avoid)
        print(f"Picture director: {directed} of {total} sections described, "
              f"{sum(len(s.shots) for s in script.sections)} phrase descriptions in all, {len(avoid)} with things to avoid")
        save_directed(out_dir, script, avoid)  # a failure after this point keeps the director's work for --from-package
    pool, future = ThreadPoolExecutor(max_workers=1), None
    if reels:  # one more writer call, only for a script that passed every check; it runs beside the long video's voice and pictures
        future = pool.submit(_write_reels, script, playbook, writer, reel_count, llm if director else None, avoid)
    try:
        return out_dir, render_package(
            out_dir, script, sources, voice, find, calls(), cache_dir / "voice", find_image, find_map=find_map, find_ai=find_ai, music=music,
            find_ai_reels=find_ai_reels, long_pacing=long_pacing, reel_pacing=reel_pacing,
            reels_future=future, count_calls=calls, cache_dir=cache_dir, text_overlays=text_overlays, judge=judge, avoid=avoid,
        )
    finally:
        pool.shutdown(wait=True)  # never leave the writer running against a deleted folder


def _add_avoid(avoid: dict[str, list[str]], more: dict[str, list[str]]) -> None:
    for k, v in more.items():
        avoid[k] = [*avoid.get(k, []), *(t for t in v if t not in avoid.get(k, []))]


def _phrase_shots(section) -> tuple[list[str], list[str]]:
    """(every phrase of the section's narration, its picture description): the description of the phrase itself when
    section.shots has one per phrase (the director wrote them), else its sentence's; the sentence's key words when there is none."""
    lines = tl.split_sentences(section.narration)
    texts, drafts = [], []
    for j, line in enumerate(lines):
        draft = section.shots[min(len(section.shots) - 1, j * len(section.shots) // len(lines))] if section.shots else _keywords(line)
        for _, text in tl.phrases(line):
            texts.append(text)
            drafts.append(draft)
    if section.shots and len(section.shots) == len(texts):
        drafts = list(section.shots)
    return texts, drafts


def save_directed(out_dir: Path, script: Script, avoid: dict[str, list[str]]) -> None:
    """script.json again (the director changed its shots) and avoid.json (what each description's words could wrongly bring up)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "script.json").write_text(json.dumps(script.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "avoid.json").write_text(json.dumps(avoid, indent=1, ensure_ascii=False), encoding="utf-8")


def load_avoid(folder: Path) -> dict[str, list[str]]:
    """The avoid terms saved with a package ({} when there are none or the file is unreadable)."""
    try:
        data = json.loads((folder / "avoid.json").read_text(encoding="utf-8"))
        return {str(k): [str(t) for t in v] for k, v in data.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _direct_sections(script: Script, llm: LLM, avoid: dict[str, list[str]], missing_only: bool = False) -> tuple[int, int]:
    """The picture director for the long video: one description for every spoken phrase (a sentence's draft is its hint), so the
    picture changes when the narration moves on to the next thing (16 Dec: one picture per sentence lagged behind). Replaces
    section.shots with the phrase descriptions when its reply is usable; adds what their words could wrongly bring up to `avoid`."""
    sections = [s for s in script.sections if s.narration.strip() and not (missing_only and s.shots)]
    directed = 0
    for section in sections:  # one call per section: one call for ~170 phrases could outrun the checks' 60 s timeout
        group = _phrase_shots(section)
        failed: list[int] = []
        found, more = direct_pictures(script.topic, [group], llm, failed)
        if found and len(found[0]) == len(group[0]) and not failed:
            section.shots = list(found[0])
            directed += 1
        _add_avoid(avoid, more)
    return directed, len(sections)


def _write_reels(script: Script, playbook: str, writer: LLM, count: int | None, llm: LLM | None, avoid: dict[str, list[str]]) -> list[Reel]:
    """write_reels, then (with an `llm`) the picture director for the reels' shots: all reels in one call."""
    reels = write_reels(script, playbook, writer, count)
    if llm is not None:
        shown = [r for r in reels if r.shots]
        found, more = direct_pictures(script.topic, [(tl.split_sentences(r.spoken()), r.shots) for r in shown], llm)
        for reel, shots in zip(shown, found):
            reel.shots = list(shots)
        _add_avoid(avoid, more)
    return reels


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


def _accepts(finder, name: str) -> bool:
    """Whether a finder takes an optional keyword such as tall= or avoid= (old finders and test fakes may not)."""
    try:
        params = inspect.signature(finder).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == name or p.kind is p.VAR_KEYWORD for p in params)


def _accepts_tall(finder) -> bool:
    return _accepts(finder, "tall")


_still_sizes: dict[str, tuple[int, int]] = {}


def _still_size(path: Path) -> tuple[int, int]:
    """(width, height) of a picture file, read from its header once; (0, 0) when unreadable."""
    key = str(path)
    if key not in _still_sizes:
        try:
            from PIL import Image
            with Image.open(path) as im:
                _still_sizes[key] = im.size
        except Exception:
            _still_sizes[key] = (0, 0)
    return _still_sizes[key]


@dataclass
class _Pick:
    """What the picture judge needs to know about one chosen shot."""
    shot: Shot
    description: str  # what the shot was searched for
    said: str  # the sentence(s) spoken during it
    avoid: tuple
    words: set
    names: set
    named: bool
    kind: str = ""  # the last-resort kind it counted in ("reused", "any_earlier"), or ""
    sentence: str = ""  # the whole sentence `said` is part of ("" when `said` is whole sentences)
    source: str = ""  # how the picture was found, for pictures.json
    score: int | None = None  # the judge's score of the first picture (1..5), None when not judged
    reason: str = ""  # the judge's reason for that score
    changed: str = ""  # how the judge replaced the picture, "" when it was kept
    first: str = ""  # the picture first chosen, when the judge replaced it


def _picture_rows(picks: list[_Pick], file: str, offset: float = 0.0) -> list[dict]:
    """pictures.json rows: for every picture shot, what was said, what was searched, how the picture was found, the judge's
    score and what it changed, so a weak picture can be traced to its cause."""
    return [{
        "file": file, "start": round(p.shot.start - offset, 2), "end": round(p.shot.end - offset, 2),
        "said": p.said, **({"sentence": p.sentence} if p.sentence and p.sentence != p.said else {}),
        "searched": p.description, **({"avoid": list(p.avoid)} if p.avoid else {}),
        "found_by": p.source, "picture": p.shot.clip.name if p.shot.clip else None,
        **({"judge_score": p.score, "judge_reason": p.reason} if p.score is not None else {}),
        **({"replaced": p.changed, "first_picture": p.first} if p.changed else {}),
    } for p in sorted(picks, key=lambda p: p.shot.start)]


def _tags_fit(tags: set[str], words: set[str], names: set[str]) -> bool:
    strong = words - WEAK
    if not names <= tags:
        return False
    return len(tags & strong) >= min(2, len(strong)) if strong else bool(tags & words)


def _by_name(description: str) -> str:
    """The proper name in a picture description, as its own search: "Chandra X-ray Observatory control room" -> "Chandra X-ray
    Observatory". Photo archives want every word of a search in the file's text, so the whole description often finds nothing.
    "" when there is no name to go by."""
    kept = [w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", description) if w[0].isupper() or w[0].isdigit()]
    return " ".join(kept) if any(len(w) > 3 and w[0].isupper() for w in kept) else ""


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
        bank: list[Clip] | None = None, vertical: bool = False, avoid: dict[str, list[str]] | None = None,
    ):
        self.avoid = {} if avoid is None else avoid  # description -> things its words could wrongly bring up (shared, filled by the director)
        self.log: list[_Pick] = []  # every picture shot chosen, for the judge
        self.passed: set[str] = set()  # picture files the judge accepted
        self.rejected: set[str] = set()  # picture files the judge sent back: never shown again in this video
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
        return not self._is_last(clip) and self.uses.get(clip.path.name, 0) < MAX_USES and clip.path.name not in self.rejected

    def credited(self) -> list[Clip]:
        """The clips for the credits: every one shown, without a picture the judge sent back that is no longer on screen."""
        return [c for c in self.clips if not (c.path.name in self.rejected and self.uses.get(c.path.name, 0) == 0)]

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
        return _tags_fit(clip.tags, words, names)

    def _reuse(self, words: set[str], length: float, names: set[str], pool: list[Clip] | None = None) -> tuple[Clip | None, int]:
        best, score, best_shape = None, 0, 2
        for clip in self.clips if pool is None else pool:
            if not self._may_show(clip) or self._remaining(clip) < length or not self._fits(clip, words, names):
                continue
            overlap = len(clip.tags & words)
            shape = shape_rank(*_still_size(clip.path), True if self.vertical else None) if clip.path.suffix.lower() in STILLS else 1
            if overlap > score or (best is not None and overlap == score and shape < best_shape):  # ties go to the frame's shape
                best, score, best_shape = clip, overlap, shape
        return best, score

    def _find(
        self, query: str, words: set[str], photo: bool = False, finder: Finder | None = None, names: set[str] = frozenset(),
        used: set[str] | None = None, avoid: tuple = (), allow: Callable[[Clip], bool] | None = None,
    ) -> Clip | None:
        """The best new picture for a query, not yet counted as used (`_new` does that). `used` replaces the pictures to skip;
        `allow` replaces the "not right after itself, at most MAX_USES" test."""
        if not query.strip():
            return None
        search = finder or (self.find_image if photo else self.find)
        # 16 Dec: the shape preference made the long video worse (a less fitting landscape picture beat a better portrait one), so
        # only the reels ask for their shape; the long video takes the most fitting picture whatever its shape
        extra = {"tall": True} if self.vertical and finder is None and _accepts_tall(search) else {}
        if finder is None and avoid and _accepts(search, "avoid"):
            extra["avoid"] = avoid
        if finder is None and _accepts(search, "fits"):
            # each source offers only what may be used: a near miss from the first source used to end the search there
            extra["fits"] = lambda tags: _tags_fit(tags, words, names)
        if finder is None and names and _accepts(search, "by_name"):
            extra["by_name"] = _by_name(query)
        clip = search(query, (words - WEAK) or words, self.used if used is None else used, **extra)
        if clip is not None and finder is None and not self._fits(clip, words, names):
            return None  # the best the site had is about something else: better a map, AI picture or card
        if clip is not None and finder is not None and finder is self.find_ai and relevance.shows_text(query, clip.path):
            return None  # an AI picture with writing or a watermark in it is simply not used
        # a map may continue right after itself (one phrase's map split by the hold limit); other pictures may not
        continues = finder is self.find_map and clip is not None and self._is_last(clip) and clip.path.name not in self.rejected
        if clip is not None and not continues and not (allow or self._may_show)(clip):
            return None  # a picture that is on screen now, or already shown twice
        return clip

    def _new(
        self, query: str, words: set[str], photo: bool = False, finder: Finder | None = None, names: set[str] = frozenset(),
        avoid: tuple = (),
    ) -> Clip | None:
        clip = self._find(query, words, photo, finder, names, avoid=avoid)
        if clip is not None:
            self.used.add(clip.path.name)
            if clip.path.name not in self.shown:  # a map may come back; it is credited once
                self.clips.append(clip)
            self.shown[clip.path.name] = 0.0
        return clip

    def _bank_fit(self, words: set[str], length: float, names: set[str], query: str, avoid: tuple) -> Clip | None:
        """A bank picture that shares strong words with the description and also passes the picture check for it (and its avoid
        terms); the best few are looked at, then the bank is given up on."""
        pool = list(self.bank)
        for _ in range(BANK_TRIES):
            clip, _score = self._reuse(words, length, names, pool)
            if clip is None or relevance.clears(query, clip.path, avoid):
                return clip
            pool.remove(clip)
        return None

    def shot(
        self, start: float, end: float, query: str, fallback_query: str, words: set[str], named: bool | None = None,
        ai_ok: bool = False, said: str = "", sentence: str = "",
    ) -> Shot:
        """A map for "map: Egypt"; a named thing ("Gatun Lake") first as a real photo; a general scene as a stock clip,
        then, only when ai_ok, an AI illustration."""
        length = end - start
        description = query
        avoid = tuple(self.avoid.get(query, ()))
        named = _names(query) if named is None else named
        clip = None
        if query[:4].lower() == "map:":
            query = query[4:].strip()
            clip = map_clip = self._new(query, words, finder=self.find_map)
            named = True  # an unknown country is searched as a named photo
        else:
            map_clip = None
        names = _words(" ".join(w for w in re.findall(r"[A-Za-z']+", query) if w[0].isupper())) if named else set()
        how = "map" if clip else ""
        old, score = (None, 0) if clip else self._reuse(words, length, names)
        if not clip and old is not None and score >= 2 and not named:
            clip, how = old, "an earlier clip that matches well"
        # 16 Dec: the owner prefers moving pictures; a named thing still needs its name in the clip's words (_fits)
        if named:
            steps = [("stock video", lambda: self._new(query, words, names=names, avoid=avoid)),
                     ("photo", lambda: self._new(query, words, photo=True, names=names, avoid=avoid))]
        else:
            steps = [("stock video", lambda: self._new(query, words, avoid=avoid)),
                     ("AI picture", lambda: self._new(query, words, finder=self.find_ai) if ai_ok else None),
                     ("photo", lambda: self._new(query, words, photo=True, avoid=avoid))]
        steps += [("an earlier clip", lambda: old),
                  ("the section's search", lambda: self._new(fallback_query, words, names=names, avoid=avoid)),
                  # an AI picture of this very phrase beats a topic-bank picture that only shares words with it
                  ("AI picture (fallback)", lambda: self._new_ai(query, words)),
                  # a bank picture that fits and passes the picture check is better than a repeat
                  ("topic bank", lambda: self._bank_fit(words, length, names, query, avoid))]
        for label, step in steps:
            if clip:
                break
            clip, how = step() or None, label
        self.weak = False
        offset, kind = None, ""
        if clip is None:
            clip, offset, kind = self._again(words, length, query, avoid)  # an earlier picture shown again
            how = f"shown again ({kind})"
            self.weak = True
            self.fallbacks[kind] += 1
        if clip is None:  # d. the video has no picture at all yet
            return Shot(start, end, None)
        self._register(clip)
        shot = self._place(clip, start, end, query, offset, clip is map_clip)
        self.log.append(_Pick(shot, description, said, avoid, words, names, named, kind if self.weak else "", sentence, how))
        return shot

    def _place(self, clip: Clip, start: float, end: float, query: str, offset: float | None = None, is_map: bool = False) -> Shot:
        """The shot showing `clip` over [start, end), counted as used."""
        length = end - start
        what = "map" if is_map else "photo" if clip.path.suffix.lower() in STILLS else "video"
        crop = self._crop(clip, query) if what == "photo" else None
        at = self.shown[clip.path.name] if offset is None else offset
        if what == "video":
            # many stock clips fade in from black: start after it, but never past the clip's end
            at = max(at, min(_lead_black(clip.path), max(0.0, (clip.seconds or 10.0) - 0.5)))
        shot = Shot(start, end, clip.path, at, crop=crop, kind=what)
        # a photo's first showing uses it up (it comes back only as a last resort, cropped differently); a video clip's next part can be shown later
        self.shown[clip.path.name] = clip.seconds if clip.path.suffix.lower() in STILLS else shot.offset + length
        self.uses[clip.path.name] = self.uses.get(clip.path.name, 0) + 1
        self.last = clip
        return shot

    def _crop(self, clip: Clip, text: str):
        """The crop box of a photo: the part the picture check says shows `text` (else the centre, None). A second showing of the
        same photo gets another box than the first."""
        name = clip.path.name
        if name not in self.crops:  # 16 Dec: the whole picture in the long video, nothing of it cut away
            self.crops[name] = relevance.focus(text, clip.path, self.vertical) if self.vertical else None
            return self.crops[name]
        return _another_crop(self.crops[name], self.vertical) if self.vertical else None  # the long video never crops

    def data(self, start: float, end: float, beat: dict, size: tuple[int, int], out: Path) -> Shot | None:
        """A data scene over a bank picture as one shot, or None when the beat cannot be drawn (the caller makes a normal shot)."""
        text = " ".join(str(beat.get(k, "")) for k in ("title", "type"))
        pool = [c for c in self.bank if c.path.suffix.lower() in STILLS and self._may_show(c)]
        back = max(pool, key=lambda c: (len(c.tags & _words(text)), self.uses.get(c.path.name, 0) == 0), default=None)
        try:
            made = scenes.render(beat, back.path if back else None, size, out)
        except Exception as e:  # a scene that cannot be drawn must not fail the video
            logging.getLogger(__name__).warning("data scene skipped: %s: %s", type(e).__name__, e)
            calllog.degrade("data_graphic", f"the data graphic '{beat.get('title', '?')}' could not be drawn ({type(e).__name__}: {str(e)[:100]}); a normal picture is used")
            return None
        if back is not None and made == back.path or not Path(made).exists():
            calllog.degrade("data_graphic", f"the data graphic '{beat.get('title', '?')}' had unusable data; a normal picture is used")
            return None  # the beat's data was unusable: scenes.render handed the picture back
        if back is not None:
            self._register(back)  # the darkened picture is on screen: credited, counted, and not repeated next
            self.uses[back.path.name] = self.uses.get(back.path.name, 0) + 1
            self.last = back
        return Shot(start, end, Path(made), 0.0, kind="data")

    def _ai_query(self, query: str, words: set[str]) -> str:
        """The AI picture's prompt: the description without person words, when at least two strong words are left; else ""."""
        strong = {w for w in words - WEAK if not _person(w)}
        if len(strong) < 2:
            return ""
        kept = [t for t in re.findall(r"[a-z]+", query.lower()) if not _person(t)]
        return " ".join(kept) if len(_words(" ".join(kept)) - WEAK) >= 2 else " ".join(sorted(strong))

    def _new_ai(self, query: str, words: set[str]) -> Clip | None:
        """An AI picture for the description without person words, when at least two strong words are left."""
        return self._new(self._ai_query(query, words), words, finder=self.find_ai)

    def _again(
        self, words: set[str], length: float, query: str = "", avoid: tuple = (),
    ) -> tuple[Clip | None, float | None, str]:
        """A picture shown again, from the topic bank (earlier clips when there is no bank): never the one on screen just before,
        never one already shown twice; one that matches the words first, then one not shown yet. Of the best few, the first that
        passes the picture check for `query` (when given) wins. A video continues at its unshown part when that is long enough,
        else restarts from 0."""
        pool = [c for c in (self.bank or self.clips) if self._may_show(c)]
        if not pool:
            return None, None, "card"
        ranked = sorted(pool, key=lambda c: (bool(c.tags & words), self.uses.get(c.path.name, 0) == 0, len(c.tags & words), self._remaining(c)), reverse=True)
        best = next((c for c in ranked[:BANK_TRIES] if relevance.clears(query, c.path, avoid)), ranked[0]) if query else ranked[0]
        return best, (self.shown.get(best.path.name, 0.0) if self._remaining(best) >= length else 0.0), "reused" if best.tags & words else "any_earlier"

    # --- sending a picture back: what the judge needs after the shots are chosen ---

    def _ok_between(self, clip: Clip, before: Path | None, after: Path | None) -> bool:
        """Whether a picture may fill a shot between two others: shown less than MAX_USES times, and not next to itself."""
        return self.uses.get(clip.path.name, 0) < MAX_USES and clip.path not in (before, after) and clip.path.name not in self.rejected

    def candidates(self, pick: _Pick, before: Path | None, after: Path | None, count: int = CANDIDATES) -> list[Clip]:
        """Up to `count` fresh pictures for a shot whose picture was sent back, found the normal way: stock and photo searches,
        then an AI picture of the description, then bank pictures that fit and pass the picture check. Not counted as used until `swap`."""
        taken = set(self.used)  # the rejected picture is in it
        ok = lambda c: self._ok_between(c, before, after)
        found: list[Clip] = []

        def add(clip: Clip | None) -> bool:
            if clip is None or clip.path.name in taken:
                return False
            taken.add(clip.path.name)
            found.append(clip)
            return True

        for photo in ((True, False) if pick.named else (False, True)):
            for _ in range(2):
                if len(found) >= count or not add(self._find(pick.description, pick.words, photo, names=pick.names, used=taken, avoid=pick.avoid, allow=ok)):
                    break
        query = self._ai_query(pick.description, pick.words)
        if query and len(found) < count:
            add(self._find(query, pick.words, finder=self.find_ai, used=taken, allow=ok))
        fits = [c for c in self.bank if c.path.name not in taken and c.path.name not in self.shown and ok(c) and self._fits(c, pick.words, pick.names)]
        for clip in sorted(fits, key=lambda c: -len(c.tags & pick.words))[:BANK_TRIES]:
            if len(found) >= count:
                break
            if relevance.clears(pick.description, clip.path, pick.avoid):
                add(clip)
        return found

    def fresh_ai(self, pick: _Pick, before: Path | None, after: Path | None, tried: list[Clip]) -> Clip | None:
        """An AI picture of the description that is not one of `tried`, or None."""
        query = self._ai_query(pick.description, pick.words)
        clip = self._find(query, pick.words, finder=self.find_ai, used=set(), allow=lambda c: self._ok_between(c, before, after)) if query else None
        # an AI picture is cached by its prompt: the same description gives back the rejected picture itself
        return None if clip is not None and (clip.path.name in {c.path.name for c in tried} or clip.path == pick.shot.clip) else clip

    def repeat(self, pick: _Pick, before: Path | None, after: Path | None) -> tuple[Clip | None, float | None]:
        """A picture the judge accepted, shown again (best word match first), with where in it to start; (None, None) when none may be."""
        pool = [c for c in self.clips if c.path.name in self.passed and self._ok_between(c, before, after)]
        if not pool:
            return None, None
        best = max(pool, key=lambda c: (len(c.tags & pick.words), self.uses.get(c.path.name, 0) == 0, self._remaining(c)))
        length = pick.shot.end - pick.shot.start
        return best, (self.shown.get(best.path.name, 0.0) if self._remaining(best) >= length else 0.0)

    def swap(self, pick: _Pick, clip: Clip, offset: float | None = None, repeated: bool = False) -> Shot:
        """The shot of `pick` with `clip` in place of its rejected picture; the pick now records the new shot."""
        old = pick.shot
        pick.first = pick.first or old.clip.name
        self.rejected.add(old.clip.name)
        self.uses[old.clip.name] = max(0, self.uses.get(old.clip.name, 0) - 1)
        if pick.kind:
            self.fallbacks[pick.kind] -= 1
        self._register(clip)
        pick.shot = self._place(clip, old.start, old.end, pick.description, offset)
        pick.kind = "reused" if repeated else ""
        if repeated:
            self.fallbacks["reused"] += 1
        return pick.shot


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


def configure_channel(bank_padding=None, picture_rules: str = "") -> None:
    """The channel's own backup search angles and picture rules, set once per run from its profile, so every category
    (not only history) gets searches and picture checks that fit it. Empty values keep the neutral defaults."""
    global BANK_PADDING
    BANK_PADDING = tuple(w for w in (bank_padding or ()) if str(w).strip()) or _NEUTRAL_PADDING
    set_picture_rules(picture_rules)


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


def _beat_time(beat: dict, sentences: list) -> float | None:
    """When the narration speaks about a beat: the start of the sentence sharing the most words (at least two) with the beat's
    title, labels, years and value; None when no sentence does."""
    entries = beat.get(scenes.REQUIRED.get(beat.get("type"), ""), [])
    parts = [str(beat.get("title", "")), str(beat.get("value", "")), str(beat.get("unit", ""))]
    for e in entries if isinstance(entries, list) else []:
        if isinstance(e, dict):
            parts += [str(e.get("label", "")), str(e.get("year", "")), str(e.get("value", ""))]
    key = lambda text: {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 3 or w.isdigit()}  # noqa: E731
    wanted = key(" ".join(parts))
    best, score = None, 1
    for s in sentences:
        n = len(wanted & key(s.text))
        if n > score:
            best, score = s, n
    return None if best is None else best.start


def _timed_slots(spans: list[tuple[float, float]], beats: list[dict], times: list[float | None]) -> list[tuple[int, dict]]:
    """(slot, beat) for every beat: the slot where its sentence starts, else spread evenly; never slot 0, one beat per slot, in
    order of slot."""
    even = beat_slots(len(spans), len(beats))
    taken, out = set(), []
    for j, (beat, t) in enumerate(zip(beats, times)):
        if t is not None:
            slot = next((i for i, (x, _) in enumerate(spans) if x >= t - 0.3), len(spans) - 1)
        else:
            slot = even[min(j, len(even) - 1)] if even else 0
        slot = max(1, slot)
        while slot in taken:
            slot += 1
        if slot < len(spans):
            taken.add(slot)
            out.append((slot, beat))
    return sorted(out, key=lambda sb: sb[0])


def _lost_beat(beat: dict, why: str) -> None:
    calllog.degrade("data_graphic", f"the data graphic '{beat.get('title', '?') if isinstance(beat, dict) else '?'}' was dropped: {why}")


def shots_for(
    footage: "_Footage", spans: list[tuple[float, float]], beats: list[dict], size: tuple[int, int], folder: Path, tag: str,
    picture: Callable[[float, float], Shot], hold: float, beat_times: list[float | None] | None = None,
) -> list[Shot]:
    """The shots of one section or reel: `spans` cut so no picture is held longer than `hold`, each beat's data scene taking
    the slot it starts at and the following slots until it is covered. A beat that cannot be drawn leaves a normal picture shot.
    With `beat_times` (when the narration speaks about each beat, or None) a beat starts at the slot of that moment."""
    spans = cap_spans(spans, hold)  # a new list: shots_for may split a span in it
    all_beats = list(beats)
    if beats and beat_times is not None and len(beat_times) == len(beats) and len(spans) >= 2:
        pairs = _timed_slots(spans, beats, beat_times)
        slots, beats = [sl for sl, _ in pairs], [bt for _, bt in pairs]
    else:
        slots = beat_slots(len(spans), len(beats)) if beats else []
    for beat in all_beats:  # a beat with no slot of its own is not drawn: said, not lost quietly
        if not any(beat is placed for placed in beats[:len(slots)]):
            _lost_beat(beat, "there was no free picture slot for it")
    shots, i, b = [], 0, 0
    while i < len(spans):
        while b < len(slots) and slots[b] < i:
            _lost_beat(beats[b], "an earlier data scene already covered its slot")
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
            else:
                _lost_beat(beat, "the scene code could not read it" if not need else
                           f"the narration around it covers only {(cut or end) - start:.1f} s of its {need:.1f} s")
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


# the limiter sits 6 dB under full scale: the AAC encode adds up to about 1.1 dB (measured 16 Dec), but the first cloud video
# (issue 6, 21 Dec) still peaked at -1.1 dBTP with the limiter 5 dB under, so one more dB of room keeps it under -1.5
LEVEL_CHAIN = "acompressor=threshold=0.1:ratio=3:attack=5:release=120,volume={gain:.2f}dB,alimiter=limit=0.5:level=disabled:attack=1:release=60"
LEVEL_PASSES, LEVEL_CLOSE = 5, 0.3  # gain corrections at most, and how near -14 LUFS is near enough


def normalize_loudness(narration: Path, out: Path) -> None:
    """The narration at -14 LUFS with true peaks under -1.5 dBTP, at 48 kHz.

    A gentle compressor evens the voice, a gain lifts it and a limiter 4 dB under full scale holds the peaks, leaving room
    for the overshoot the AAC encode adds. The limiter takes back some of the gain, so the result is measured and the gain
    corrected until it lands within LEVEL_CLOSE of the target (one-pass loudnorm ended up 1.5 LU short with peaks too hot).
    """
    target = -14.0
    loudness, _ = measure_loudness(narration)
    gain = target - loudness
    last = None
    for _ in range(LEVEL_PASSES):
        r = subprocess.run(
            [ffmpeg_exe(), "-y", "-nostdin", "-hide_banner", "-i", str(narration), "-af", LEVEL_CHAIN.format(gain=gain),
             "-ar", str(LOUDNESS_RATE), "-ac", "1", str(out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {r.stderr[-300:]}")
        loudness, _ = measure_loudness(out)
        if abs(loudness - target) <= LEVEL_CLOSE:
            return
        step = target - loudness
        if last is not None and gain != last[0]:
            moved = (loudness - last[1]) / (gain - last[0])  # LU per dB of gain: the limiter takes part of every raise back
            if moved > 0.1:
                step = max(-6.0, min(6.0, step / moved))
        last = (gain, loudness)
        gain += step
    calllog.degrade("loudness", f"the narration ends at {loudness:.1f} LUFS after {LEVEL_PASSES} level passes (target {target:g})")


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
            credit = music.with_name(music.name + ".credit")  # a free-licence track carries its credit line (autopilot.music)
            narration, used = work / f"{tag}mixed.wav", (credit.read_text(encoding="utf-8").strip() if credit.is_file() else "") or music.name
        except Exception as e:  # a broken track must not fail the run: the video goes out without music
            print(f"Music skipped: {type(e).__name__}")
            calllog.degrade("music", f"the music track {music.name} could not be mixed ({type(e).__name__}: {str(e)[:100]}); the video has no music")
    try:
        normalize_loudness(narration, work / f"{tag}level.wav")
        narration = work / f"{tag}level.wav"
    except Exception as e:  # a failed level pass must not fail the run
        print(f"Loudness skipped: {type(e).__name__}")
        calllog.degrade("loudness", f"the loudness pass failed ({type(e).__name__}: {str(e)[:100]}); the narration is not levelled to -14 LUFS")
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
    pictures: list = field(default_factory=list)  # pictures.json rows of the reels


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
    return footage.shot(x, y, described, reel.title, _words(described) or _words(said), named, bool(reel.shots) and _ai_ok(described), said)


_BLACK: dict[str, float] = {}
_BLACK_LOCK = threading.Lock()


def _lead_black(path: Path) -> float:
    """Seconds of black at the start of a video clip (a fade-in), 0.0 when none or unreadable; measured once per file."""
    with _BLACK_LOCK:
        if str(path) in _BLACK:
            return _BLACK[str(path)]
    try:
        r = subprocess.run([ffmpeg_exe(), "-nostdin", "-hide_banner", "-t", "8", "-i", str(path), "-vf", "blackdetect=d=0.1:pix_th=0.10",
                            "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=60)
        m = re.search(r"black_start:0(?:\.0+)?\s+black_end:([\d.]+)", r.stderr)
        seconds = float(m.group(1)) + 0.1 if m else 0.0
    except (OSError, subprocess.SubprocessError, ValueError):
        seconds = 0.0
    with _BLACK_LOCK:
        _BLACK[str(path)] = seconds
    return seconds


def _thumb(path: Path, at: float) -> bytes | None:
    return relevance.thumbnail(path, at)


def _rescored(judge: PictureJudge, topic: str, pick: "_Pick", jpeg: bytes | None) -> bool:
    """Whether a replacement may go on screen: the judge scores it like the first picture (issue 6: replacements were never
    scored, so a rejected picture could be swapped for another poor one). True when it scores WEAK or better, and when it cannot
    be scored (no thumbnail, the judge stopped or is out of calls), so a replacement is never blocked by a missing judge."""
    if jpeg is None or judge.skipped or judge.calls >= judge.max_calls:
        return True
    score = judge.check(topic, [{"description": pick.description, "said": pick.said, "sentence": pick.sentence, "jpeg": jpeg}])[0]
    if score is None:
        return True
    judge.count(checked=1)
    return score >= WEAK_SCORE


def _repick(footage: _Footage, judge: PictureJudge, topic: str, pick: _Pick, before: Path | None, after: Path | None,
            weak: bytes | None = None) -> Shot | None:
    """A new shot for a rejected one: the candidate the judge chooses, else an AI picture of the description, else a picture the
    judge already accepted shown again; None when none of those can be had (the shot keeps its picture).

    When the judge has stopped or is out of calls, a rejected picture is still replaced, without the judge: a fresh AI picture, else
    an accepted picture shown again.

    With `weak` (the thumbnail of a picture that is only generally on topic) the picture now on screen is candidate 1 and is kept
    when the judge chooses it, none, or nothing better is found: a weak picture is improved, never made worse (and is simply kept
    when the judge cannot be asked)."""
    capped = judge.skipped or judge.calls >= judge.max_calls  # no call left to choose with: skip the searches, go to the AI picture or a repeat
    if capped and weak is not None:
        return None
    tried = [] if capped else footage.candidates(pick, before, after)
    shown = [(c, _thumb(c.path, 0.5)) for c in tried]
    shown = [(c, j) for c, j in shown if j]
    if weak is not None:
        if not shown:
            return None
        best = judge.choose(topic, pick.said, pick.description, [weak] + [j for _, j in shown], current_first=True)
        if best is None or best == 0:
            return None
        footage.passed.add(shown[best - 1][0].path.name)
        pick.changed = f"judge: a better candidate ({best}) replaced this weak picture"
        return footage.swap(pick, shown[best - 1][0])
    best = judge.choose(topic, pick.said, pick.description, [j for _, j in shown]) if shown else None
    if best is not None and _rescored(judge, topic, pick, shown[best][1]):
        footage.passed.add(shown[best][0].path.name)
        pick.changed = f"judge: replaced with candidate {best + 1} of {len(shown)}"
        return footage.swap(pick, shown[best][0])
    clip = footage.fresh_ai(pick, before, after, tried)
    if clip is not None and _rescored(judge, topic, pick, _thumb(clip.path, 0.5)):
        pick.changed = "judge: replaced with a new AI picture"
        return footage.swap(pick, clip)
    clip, offset = footage.repeat(pick, before, after)
    if clip is not None:
        pick.changed = "judge: replaced with an accepted picture shown again"
    return footage.swap(pick, clip, offset, True) if clip is not None else None


def _review(footage: _Footage, shots: list[Shot], judge: PictureJudge, topic: str) -> None:
    """Judge the picture shots (not data scenes, maps or cards), in order, and change the rejected ones in the list."""
    by_shot = {id(p.shot): p for p in footage.log}
    rows, no_thumb = [], 0
    for i, s in enumerate(shots):
        pick = by_shot.get(id(s))
        if pick is not None and s.clip is not None and s.kind != "map":
            jpeg = _thumb(s.clip, s.offset + min(1.0, (s.end - s.start) / 2))
            if jpeg:
                rows.append((i, pick, jpeg))
            else:
                no_thumb += 1
    if no_thumb:
        judge.count(unjudged=no_thumb)
        calllog.degrade("picture_judge", f"{no_thumb} picture(s) had no readable thumbnail and were not judged")
    if not rows:
        return
    items = [{"description": p.description, "said": p.said, "sentence": p.sentence, "jpeg": j} for _, p, j in rows]
    verdicts = judge.check(topic, items)
    for (_, pick, _j), v, item in zip(rows, verdicts, items):
        pick.score, pick.reason = v, item.get("reason", "")
    judge.count(checked=sum(v is not None for v in verdicts))
    footage.passed |= {p.shot.clip.name for (_, p, _j), v in zip(rows, verdicts) if v is not None and v >= GOOD}
    rejected = [(i, p, None) for (i, p, _j), v in zip(rows, verdicts) if v is not None and v < WEAK_SCORE]
    weak = [(i, p, j) for (i, p, j), v in zip(rows, verdicts) if v == WEAK_SCORE]
    judge.count(rejected=len(rejected), weak=len(weak))
    kept = 0
    for i, pick, jpeg in rejected + weak:  # the worst first: when calls run out, the weak ones keep their pictures
        new = _repick(footage, judge, topic, pick, shots[i - 1].clip if i > 0 else None, shots[i + 1].clip if i + 1 < len(shots) else None, jpeg)
        if new is not None:
            shots[i] = new
            judge.count(replaced=1)
        elif jpeg is None:
            kept += 1  # a rejected picture that nothing could replace stays on screen
    if kept:
        calllog.degrade("picture_judge", f"{kept} rejected picture(s) could not be replaced and stay in the video")


def _judge_shots(footage: _Footage, shots: list[Shot], judge: PictureJudge | None, topic: str) -> list[Shot]:
    """The shots after the picture judge has looked at them: rejected pictures replaced. Without a judge, or when it fails, the
    shots as they were chosen; it never raises."""
    if judge is None:
        return shots
    out = list(shots)
    try:
        _review(footage, out, judge, topic)
    except Exception as e:
        print(f"Picture judge skipped: {type(e).__name__}: {e}")
        calllog.degrade("picture_judge", f"the picture check crashed ({type(e).__name__}: {str(e)[:150]}); pictures after this are not judged")
    return out


def _outside(spans: list[tuple[float, float]], length: float, least: float = 0.5) -> list[tuple[float, float]]:
    """The parts of 0..length that no span covers (each at least `least` seconds): where the reel's "Part N/M" tag may show."""
    out, at = [], 0.0
    for a, b in sorted(spans):
        if a - at >= least:
            out.append((at, a))
        at = max(at, b)
    if length - at >= least:
        out.append((at, length))
    return out


def _check(stop: threading.Event | None) -> None:
    if stop is not None and stop.is_set():
        raise RuntimeError("the long video failed; the reels branch stopped")


def _shown(overlays: list[Overlay], text_overlays: bool) -> list[Overlay]:
    """The overlays to draw: all of them, or with the profile's text_overlays off only the small "Part N/M" label
    (no titles, headings, numbers, hooks or end cards written over the pictures; captions and data scenes stay)."""
    return overlays if text_overlays else [o for o in overlays if o.style == "label"]


def _render_reels(
    reels: list[Reel], work: Path, out_dir: Path, voice: Voice, voice_cache: Path | None, find: Finder,
    find_image: Finder | None, find_map: Finder | None, find_ai: Finder | None, music: Path | None, pacing: tl.Pacing,
    stop: threading.Event | None = None, bank: list[Clip] | None = None, text_overlays: bool = True,
    judge: PictureJudge | None = None, avoid: dict[str, list[str]] | None = None, topic: str = "",
) -> MadeReels:
    """Every reel as its own 9:16 video. All reels are voiced together (one TTS call per voice engine), then split by sentence."""
    folder = work / "reels"
    folder.mkdir(exist_ok=True)
    texts = [tl.split_sentences(r.spoken()) for r in reels]
    _check(stop)
    calllog.step(f"Reels: voicing {len(reels)} reels")
    with _VOICE_LOCK:
        narrated = narrate(voice, texts, folder, voice_cache)  # the voice slot puts a blank line between reels: a clear pause
    narration = folder / "narration.wav"
    voice_issues = [Issue("media", m) for m in narrated.issues]
    join_wavs([p for ps in narrated.paths for p in ps], [g for gs in tl.gaps_after(narrated.lengths) for g in gs], narration)
    narration, _ = _finish_audio(narration, folder, music)
    spoken, bounds = tl.layout(narrated.lengths, texts, narrated.words)
    bounds = [(tl.snap(a), tl.snap(b)) for a, b in bounds]
    calllog.step("Reels: choosing pictures and judging them")
    footage = _Footage(find, find_image, find_map, find_ai, bank, vertical=True, avoid=avoid)
    reel_judge = judge.scoped("reels") if hasattr(judge, "scoped") else judge  # the reels' own call budget: they cannot starve the long video
    outputs, jobs, shot_log, pictures = [], [], {}, []
    for n, (reel, (a, b)) in enumerate(zip(reels, bounds)):
        mine = [s for s in spoken if s.section == n]
        picked = shots_for(
            footage, tl.plan_shots(mine, a, b, pacing), reel.beats, (1080, 1920), folder / "scenes", f"reel{n}",
            lambda x, y: _reel_shot(footage, reel, mine, x, y), HOLD_REEL, beat_times=[_beat_time(beat, mine) for beat in reel.beats],
        )
        picked = _judge_shots(footage, picked, reel_judge, topic)
        shots = _tile(_window(picked, a, b))
        length = b - a
        overlays = [
            Overlay(0.0, shots[0].end, reel.hook, "title"),  # the hook over the first picture
            *(Overlay(x, y, reel.label(), "label") for x, y in _outside([(s.start, s.end) for s in shots if s.kind == "data"], length)),
            Overlay(max(0.0, length - CLIFFHANGER_SECONDS), length, reel.cliffhanger, "card"),
        ]
        name = f"reel_{n + 1}.mp4"
        shot_log[name] = shots_json(shots)
        pictures += _picture_rows([p for p in footage.log if a <= p.shot.start < b], name, a)
        jobs.append(((narration, a, b, shots, _shown(overlays, text_overlays), captions.karaoke_ass(spoken, a, b, vertical=True, low=[(s.start, s.end) for s in picked if s.kind == "data"]), folder / name), {"vertical": True}))
        outputs.append({"file": name, "role": "reel", "part": reel.part, "of": reel.of})
    _check(stop)
    calllog.step(f"Reels: rendering {len(jobs)} reels")
    render_jobs(jobs)
    _check(stop)
    for o in outputs:
        _move_out(folder, o["file"], out_dir)
    return MadeReels(outputs, footage.credited(), footage.fallbacks, narrated.calls, narrated.engine, narrated.voice, voice_issues, shot_log, pictures)


def render_package(
    out_dir: Path, script: Script, sources: list[Source], voice: Voice, find: Finder, llm_calls: int = 0,
    voice_cache: Path | None = None, find_image: Finder | None = None,
    find_map: Finder | None = None, find_ai: Finder | None = None, music: Path | None = None,
    find_ai_reels: Finder | None = None, long_pacing: tl.Pacing = tl.LONG, reel_pacing: tl.Pacing = tl.REEL,
    reels_failed: str = "", reels_future: Future | None = None, count_calls: Callable[[], int] | None = None,
    cache_dir: Path | None = None, text_overlays: bool = True, judge: PictureJudge | None = None,
    avoid: dict[str, list[str]] | None = None,
) -> list[Issue]:
    """Render the whole package. `judge` (a PictureJudge) checks the chosen pictures once all shots are chosen; None leaves them as chosen.
    `avoid` maps a picture description to the things its words could wrongly bring up."""
    _clear_outputs(out_dir)
    relevance.reset_stats()
    work = out_dir / "work"
    work.mkdir(parents=True)
    if avoid:  # kept with the package, so --from-package can judge and re-pick with the same terms
        (out_dir / "avoid.json").write_text(json.dumps(avoid, indent=1, ensure_ascii=False), encoding="utf-8")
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
                    calllog.degrade("reels", f"the reels could not be written ({type(e).__name__}: {str(e)[:150]}); Shorts are cut from the long video")
                    script.reels, failure[0] = [], f"{type(e).__name__}: {e}"
            if not script.reels:
                return None
            long_voiced.wait()  # the long video gets the voice first: if the quota runs out, the reels fall back, not the long video
            _check(stop)
            # a shared find_ai is then used from two threads (its limit can be exceeded by one); __main__ always passes separate finders
            return _render_reels(script.reels, work, out_dir, voice, voice_cache, find, find_image, find_map, find_ai_reels or find_ai, music, reel_pacing, stop, bank, text_overlays, judge, avoid, script.topic)
        except BaseException as e:  # voice, pictures or ffmpeg failed: a run never ends without vertical videos
            print(f"Reels failed, cutting Shorts from the long video instead: {type(e).__name__}: {e}")
            calllog.degrade("reels", f"the reels failed ({type(e).__name__}: {str(e)[:150]}); Shorts were cut from the long video instead")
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
        calllog.step(f"Long video: voicing {sum(len(t) for t in texts)} sentences")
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
        calllog.step("Long video: choosing a picture for every phrase")
        footage = _Footage(find, find_image, find_map, find_ai, bank, avoid=avoid)
        shots: list[Shot] = []
        overlays = [Overlay(0.0, TITLE_SECONDS, script.title, "title")]
        for n, (section, (a, b)) in enumerate(zip(script.sections, bounds)):
            mine = [s for s in spoken if s.section == n]
            texts, described_all = _phrase_shots(section)
            of_sentence = [j for j, s in enumerate(mine) for _ in tl.phrases(s.text)]  # the sentence each phrase is in
            plan = tl.plan_phrase_shots(mine, a, b, MIN_PHRASE_SHOT)
            merged = []
            for x, y, k in plan:  # phrases sharing one map stay one shot: a map may not follow itself
                same = merged and k < len(described_all) and merged[-1][2] < len(described_all) and \
                    described_all[k].lower().startswith("map:") and described_all[k] == described_all[merged[-1][2]]
                if same:
                    merged[-1] = (merged[-1][0], y, merged[-1][2])
                else:
                    merged.append((x, y, k))
            plan = merged
            marks = [(x, k) for x, _, k in plan]

            def picture(x: float, y: float, section=section, mine=mine, texts=texts, described_all=described_all,
                        of_sentence=of_sentence, marks=marks, a=a) -> Shot:
                # the phrase being said when the shot starts (each shot starts LEAD before its phrase)
                k = max((k for t, k in marks if t <= x + 1e-6), default=0)
                k = min(k, len(texts) - 1) if texts else 0
                described = described_all[k] if described_all else _keywords(mine[0].text)
                named = described[:1].isupper() or _names(described)  # the AI writes general scenes in lower case
                ai_ok = bool(section.shots) and _ai_ok(described)  # only the model's own lower-case scene descriptions
                said = texts[k] if texts else mine[0].text
                sentence = mine[of_sentence[k]].text if of_sentence else said
                shot = footage.shot(x, y, described, section.visual_query, _words(described) or _words(said), named, ai_ok, said, sentence)
                if footage.weak and section.heading.strip() and x >= a + TITLE_SECONDS:  # the heading as text over the picture
                    overlays.append(Overlay(x, y, section.heading, "title"))
                return shot

            section_shots = shots_for(footage, [(x, y) for x, y, _ in plan], section.beats, (1920, 1080), work / "scenes", f"s{n}",
                                      picture, HOLD_LONG, beat_times=[_beat_time(beat, mine) for beat in section.beats])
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

        calllog.step(f"Long video: the picture judge looks at {len(footage.log)} pictures")
        shots = _judge_shots(footage, shots, judge, script.topic)  # every picture is chosen: the judge sends back the ones that do not fit

        # 3. The long video, one section at a time, then joined
        parts, jobs = [], []
        for n, (a, b) in enumerate(bounds):
            part = work / f"section_{n}.mp4"
            jobs.append(((narration, a, b, _tile(_window(shots, a, b)), _shown(_window(overlays, a, b), text_overlays), captions.karaoke_ass(spoken, a, b), part), {}))
            parts.append(part)
        calllog.step(f"Long video: rendering {len(parts)} sections ({len(_tile(shots))} shots)")
        render_jobs(jobs)
        concat(parts, work / "video.mp4", audio=narration)
        moves = [m for part in parts if moves_file(part).exists() for m in json.loads(moves_file(part).read_text(encoding="utf-8"))]
        if len(moves) == len(_tile(shots)):  # the sections' camera moves, in order, for the whole video's pan check
            moves_file(work / "video.mp4").write_text(json.dumps(moves), encoding="utf-8")
        _move_out(work, "video.mp4", out_dir)
        outputs = [{"file": "video.mp4", "role": "long"}]
        shot_log = {"video.mp4": shots_json(_tile(shots))}
        picture_log = _picture_rows(footage.log, "video.mp4")
    except BaseException:
        stop.set()
        long_voiced.set()
        if pool:
            pool.shutdown(wait=True)  # no thread keeps running against a deleted folder
        raise
    long_seconds = time.monotonic() - started

    # 4. Vertical videos: standalone reels when the script has them, else Shorts cut out of the long video
    clips, fallbacks, reel_meta, voice_info = footage.credited(), dict(footage.fallbacks), None, narrated.info()
    long_repeats = fallbacks["reused"] + fallbacks["any_earlier"]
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
            picture_log += made.pictures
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
                narration, span.start, span.end, short_shots, _shown(short_overlays, text_overlays),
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
        issues.append(Issue("media", f"{fell_back} shots fell back to a picture shown again or from the topic bank ({long_repeats} in the long video, "
                                     f"{fell_back - long_repeats} in the reels; at most {MAX_FALLBACKS} in all is fine): the searches found too few fitting pictures"))
    extra = {"reels": reel_meta}
    if judge is not None:
        print(judge.line())
        extra["picture_judge"] = judge.summary()
    write_package(
        out_dir, script, sources, clips, issues, count_calls() if count_calls else llm_calls, outputs, used_music, fallbacks, {**relevance.STATS, **relevance.status()},
        voice=voice_info, extra=extra, shots=shot_log,
    )
    (out_dir / "pictures.json").write_text(json.dumps(picture_log, indent=1, ensure_ascii=False), encoding="utf-8")
    if not defects:
        shutil.rmtree(work)
    return issues
