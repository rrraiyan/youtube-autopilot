"""Two small helpers that make picture choice understand the topic. Both use only the cheap model and never fail a run.

The picture director rewrites every shot's description once, before pictures are searched, and lists what each description's
words could wrongly bring up ("avoid"). The picture judge looks at the pictures that were chosen, in batches, and sends back
the ones that do not fit the sentence or the topic.
"""
import json
import threading
import time
from typing import Callable

from autopilot import calllog
from autopilot.decisions import PictureTask

BATCH = 8  # pictures judged per call
MAX_CALLS = 160  # judge calls per video, reels included (about 35 checks, the rest for re-picks)
MAX_FAILURES = 3  # failed calls in a row (network, unreadable reply) before the judge stops asking; a used-up daily quota stops it at once
PER_MINUTE_WAIT = 60.0  # seconds the judge waits after a per-minute 429
MAX_WAITS = 5  # rate-limit waits per video before the judge stops (each costs about 80 s with the client's own retries)
GOOD, WEAK = 4, 3  # scores: GOOD and up is kept; WEAK is kept only when no candidate does better; below WEAK is replaced
MAX_AVOID = 4
MAX_WORDS = 10  # a rewritten description longer than this is not a description

PICTURE_RULES = ""  # the channel's own picture rules (its playbook's "## Pictures" section), set once per run


def set_picture_rules(rules: str) -> None:
    global PICTURE_RULES
    PICTURE_RULES = (rules or "").strip()


def _channel_rules() -> str:
    return f"\nThe channel's own picture rules (follow them; they win over the general examples below):\n{PICTURE_RULES}\n" if PICTURE_RULES else ""


DIRECTOR_PROMPT = """You are the picture director of a YouTube video about: {topic}
{channel}
Below are the parts of the video. Each has its spoken phrases in order (each phrase is on screen for 2 to 4 seconds, while it is
said) and a draft picture description for every phrase (the draft of the sentence it is in). Rewrite each draft into a description
of what to show WHILE THAT PHRASE IS SAID, to search stock footage and photo sites with, and list what its words could wrongly
bring up. The picture must show the thing the phrase itself names or does (not the sentence's earlier subject); phrases next to
each other about the same thing get different views of it (wide, close-up, people at work, the place). Prefer scenes that can be
filmed (moving water, people working, a camera moving over ruins) over still objects.

Rules for "search":
- 3 to 7 words naming something a camera could photograph, with the topic's context words so it cannot be confused with another
  meaning (e.g. "white quicklime powder in a Roman building", never just "lime"; "Roman concrete harbour wall", never "concrete").
- The examples below are only examples: apply the same idea to this video's own subject, whatever it is (history, science,
  geography, nature, technology, people, places).
- Never an icon, graphic, diagram, chart, split screen, animation, logo, abstract idea or "researcher at <institution>": say what
  a camera would see instead (e.g. "scientist examining a concrete sample in a laboratory").
- Search words stock sites know: plain nouns and actions, no rare terms on their own ("lime clasts" -> "white lumps in old
  mortar close-up").
- Case: when the picture is of a specific named place, object or person, start with its proper name, capitalised
  ("Pantheon Rome dome"). Otherwise write it all in lower case, even words like roman or egyptian.
- Keep what the draft is about, and keep it a picture that fits its sentence.
- Show the real thing, never an everyday metaphor or comparison from the narration (pizza dough, a rubber sheet, a bowling
  ball, a kitchen sink): when a phrase explains with a comparison, show the real subject it explains instead (e.g. "black hole
  image from the Event Horizon Telescope", "galaxy photographed by the Hubble Space Telescope"). For space, astronomy and
  physics, prefer real telescope, spacecraft, observatory and laboratory photos (NASA, ESA) over illustrations; for places,
  real photos and aerial views of that place; for the past, real sites, objects and period artworks.
Rules for "avoid": 0 to 4 short phrases for things the description's words could wrongly bring up
(e.g. ["citrus fruit", "lemon", "lime fruit"] for quicklime); [] when nothing is likely.
Give exactly one entry per draft, in order.

PARTS (JSON):
{parts}

Answer with JSON only, in this shape:
{{"parts": [{{"part": 0, "shots": [{{"search": "...", "avoid": ["..."]}}]}}]}}
"""

CHECK_PROMPT = """You check the pictures chosen for a YouTube video about: {topic}
{channel}
The pictures are attached in order, picture 1 first. For each, the sentence being spoken while it is on screen and what it was searched for:
{rows}

Score each picture from 1 to 5 for how well it shows what is being said at that moment:
5 shows exactly the thing being said; 4 clearly the right subject or place; 3 only on topic in general (a generic texture,
rock, sky, abstract or stock filler that could sit in any video on the subject); 2 barely related; 1 unrelated or misleading:
a different meaning of a word (a fruit for the mineral lime), modern unrelated people, a game, a cartoon, an icon or animation,
a wrong place or time. Modern experts, labs or building sites score 4 when the phrase is about the research or the building.
A picture that is cut off so its subject cannot be seen, blurry or with large text on it scores at most 2. Give a short "reason".

Answer with JSON only, in this shape:
{{"results": [{{"picture": 1, "score": 4, "reason": "..."}}]}}
"""

CHOOSE_PROMPT = """You choose a picture for a YouTube video about: {topic}
{channel}
Being said while the picture is on screen: {said}
Searched for: {description}

The {count} candidate pictures are attached in order, candidate 1 first. Choose the one that best shows what is being said and fits
the topic; prefer the one that shows the named thing itself over a generic one.{current}
Answer null when none of them fits (unrelated to the topic, a different meaning of a word, modern unrelated people, a game,
an animation or an icon, a wrong place).

Answer with JSON only, in this shape:
{{"best": 1}} or {{"best": null}}
"""


def _words(text) -> int:
    return len(text.split()) if isinstance(text, str) else 0


def _parts(reply: str, count: int) -> list:
    data = json.loads(reply)
    parts = data["parts"]
    if not isinstance(parts, list) or len(parts) != count:
        raise ValueError("wrong number of parts")
    return parts


def _group_shots(entry, drafts: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    """One part of the director's reply as (descriptions, avoid by description). Raises ValueError when it does not fit `drafts`."""
    shots = entry["shots"]
    if not isinstance(shots, list) or len(shots) != len(drafts):
        raise ValueError("wrong number of shots")
    found, avoid = [], {}
    for draft, shot in zip(drafts, shots):
        if draft.lower().startswith("map:"):
            found.append(draft)  # a map request is kept as written
            continue
        search = " ".join(str(shot["search"]).split())
        if not search or _words(search) > MAX_WORDS:
            raise ValueError("bad description")
        given = shot.get("avoid", [])
        terms = [" ".join(str(t).split()) for t in (given if isinstance(given, list) else [given] if isinstance(given, str) else [])]
        terms = [t for t in terms if t and _words(t) <= 6][:MAX_AVOID]
        found.append(search)
        avoid.setdefault(search, [])
        avoid[search] += [t for t in terms if t not in avoid[search]]
    return found, avoid


def direct_pictures(topic: str, groups: list[tuple[list[str], list[str]]], llm,
                    failed: list[int] | None = None) -> tuple[list[list[str]], dict[str, list[str]]]:
    """Better descriptions for the shots of `groups` (each (spoken sentences, draft descriptions)): one model call, asked once more
    when it fails or its reply is unreadable.

    Returns (descriptions for every group, avoid terms by description). A group whose reply is wrong, or every group when both calls
    fail, keeps its drafts (with no avoid terms); a note is printed, the run is marked degraded, and the indexes of those groups are
    added to `failed` when given. Never raises.
    """
    drafts = [list(d) for _, d in groups]
    if not groups:
        return drafts, {}
    parts = [{"part": n, "sentences": s, "drafts": d} for n, (s, d) in enumerate(groups)]
    prompt = DIRECTOR_PROMPT.format(topic=topic, channel=_channel_rules(), parts=json.dumps(parts, ensure_ascii=False))
    for attempt in (1, 2):
        try:
            entries = _parts(llm.complete(prompt), len(groups))
            break
        except Exception as e:
            print(f"Picture director skipped: {type(e).__name__}: {e}"[:300] + ("; asking once more" if attempt == 1 else ""))
            if attempt == 2:
                calllog.degrade("director", f"the picture director failed twice ({type(e).__name__}); {len(groups)} part(s) keep their first descriptions")
                if failed is not None:
                    failed.extend(range(len(groups)))
                return drafts, {}
    out, avoid, bad = [], {}, 0
    for n, (entry, draft) in enumerate(zip(entries, drafts)):
        try:
            found, more = _group_shots(entry, draft)
        except (ValueError, KeyError, TypeError, AttributeError):
            out.append(draft)
            bad += 1
            if failed is not None:
                failed.append(n)
            continue
        out.append(found)
        for k, v in more.items():
            avoid.setdefault(k, [])
            avoid[k] += [t for t in v if t not in avoid[k]]
    if bad:
        print(f"Picture director: {bad} of {len(groups)} parts had a bad reply and keep their first descriptions")
        calllog.degrade("director", f"{bad} of {len(groups)} parts had a bad reply and keep their first descriptions")
    return out, avoid


class PictureJudge:
    """Asks the cheap model (with pictures) whether chosen pictures fit, and which of a few candidates fits best.

    Counts its calls (at most `max_calls`; the reels get their own count from `scoped`, so the long video and the reels cannot starve
    each other). After the first failed call that cannot pass (the daily quota of every model, three failures in a row) it asks
    nothing more and `skipped` says why; the caller then still replaces rejected pictures without the judge. Nothing here raises.
    """

    def __init__(self, llm, max_calls: int = MAX_CALLS, batch: int = BATCH, say: Callable[[str], None] = print,
                 wait: Callable[[float], None] = time.sleep):
        self.llm, self.max_calls, self.batch, self._say, self._wait = llm, max_calls, batch, say, wait
        self.calls = 0
        self.skipped = ""  # why judging stopped; "" while it works
        self.failures = 0  # failed calls in a row
        self.waits = 0  # rate-limit waits so far
        self.stats = {"checked": 0, "rejected": 0, "weak": 0, "replaced": 0}
        self.unjudged = 0  # pictures no call could judge, even after the second try
        self.reasons: list[dict] = []  # why pictures were rejected, for metadata.json
        self._lock = threading.Lock()
        self._capped = False  # the call limit was announced
        self._scopes: list["_Scoped"] = []

    def scoped(self, name: str, max_calls: int | None = None) -> "_Scoped":
        """A view of this judge with its own call count and limit (default a quarter of this judge's, at least 10), sharing its model,
        its stopped state and its totals: the reels use one so they cannot use up the long video's calls, nor the other way round."""
        scope = _Scoped(self, name, max(10, self.max_calls // 4) if max_calls is None else max_calls)
        self._scopes.append(scope)
        return scope

    def count(self, **deltas: int) -> None:
        with self._lock:
            for k, v in deltas.items():
                if k == "unjudged":
                    self.unjudged += v
                else:
                    self.stats[k] += v

    def summary(self) -> dict:
        with self._lock:
            calls = self.calls + sum(s.calls for s in self._scopes)
            return {**self.stats, "unjudged": self.unjudged, "calls": calls, "skipped": self.skipped, "rejected_because": self.reasons[:40],
                    **({"calls_by_scope": {"main": self.calls, **{s.name: s.calls for s in self._scopes}}} if self._scopes else {})}

    def line(self) -> str:
        s = self.summary()
        return (f"Picture judge: {s['checked']} checked, {s['rejected']} rejected, {s['weak']} weak, {s['replaced']} replaced "
                f"({s['calls']} calls{', stopped: ' + s['skipped'] if s['skipped'] else ''})" + (f", {s['unjudged']} unjudged" if s["unjudged"] else ""))

    def _ask(self, prompt: str, jpegs: list[bytes], scope: "_Scoped | None", task: PictureTask) -> dict | None:
        """The model's JSON answer; None when judging is over (failed earlier or the call limit is reached) or this call failed."""
        owner = scope or self
        with self._lock:
            if self.skipped:
                return None
            if owner.calls >= owner.max_calls:
                announce, owner._capped = not owner._capped, True
            else:
                announce = None
                owner.calls += 1
        if announce is not None:
            if announce:
                what = f"{scope.name} " if scope else ""
                calllog.degrade("picture_judge", f"the {what}picture judge reached its limit of {owner.max_calls} calls: pictures after this are not checked")
            return None
        try:
            ask = getattr(self.llm, "judge_pictures", None)
            data = json.loads(ask(task, prompt, jpegs) if ask else self.llm.complete_images(prompt, jpegs))
            if isinstance(data, list):  # a bare list of results is the same answer
                data = {"results": data}
            if not isinstance(data, dict):
                raise ValueError("the reply is not a JSON object")
            with self._lock:
                self.failures = 0  # only failures in a row stop the judge
            return data
        except Exception as e:
            why = f"{type(e).__name__}: {e}"[:200]
            # a chain of models says whether EVERY model is out for the day; a single model's own message says so itself
            daily = e.daily if isinstance(getattr(e, "daily", None), bool) else "daily" in why.lower()
            limited = "429" in why
            with self._lock:
                self.failures += 1
                self.waits += limited
                too_slow = self.waits > MAX_WAITS
                stop = (daily or too_slow or self.failures >= MAX_FAILURES) and not self.skipped
                if stop:
                    self.skipped = why
            if stop:
                what = "daily quota used up" if daily else f"over {MAX_WAITS} rate-limit waits" if too_slow else f"{MAX_FAILURES} failed calls in a row"
                self._say(f"Picture judge stopped ({what}): {why}")
                calllog.degrade("picture_judge", f"the picture judge stopped ({what}); pictures after this are not judged, rejected ones are still replaced without it")
            else:
                self._say(f"Picture judge: a call failed ({why}); going on")
                if limited:
                    self._wait(PER_MINUTE_WAIT)  # a per-minute limit: the next minute has room again
            return None

    def _score(self, topic: str, chunk: list[dict], verdicts: list[int | None], base: int, scope: "_Scoped | None") -> None:
        """One call for the items of `chunk`; their verdicts go to verdicts[base[n]] (base maps a chunk position to a result index)."""
        rows = "\n".join(
            f'Picture {n}: being said: "{i["said"]}"'
            + (f' (in the sentence "{i["sentence"]}")' if i.get("sentence") and i["sentence"] != i["said"] else "")
            + f'; searched for: "{i["description"]}"' for n, i in enumerate(chunk, 1)
        )
        data = self._ask(CHECK_PROMPT.format(topic=topic, channel=_channel_rules(), rows=rows), [i["jpeg"] for i in chunk], scope,
                         PictureTask(topic, PICTURE_RULES, items=chunk))
        if data is None:
            return  # over, or failed: these stay unjudged (check() asks once more at the end)
        results = [r for r in data.get("results") or [] if isinstance(r, dict)]
        numbers = [str(r.get("picture")) for r in results]
        shift = 0
        if "0" in numbers:
            if str(len(chunk)) in numbers:
                return  # a 0 and a last number together: numbering unknown, every verdict could land on the wrong picture
            shift = 1  # numbered from 0
        for r in results:
            try:
                n = int(r["picture"]) + shift
                score = r.get("score")
                if isinstance(score, bool) or score is None:
                    fits = r.get("fits", score)
                    score = (GOOD if fits else 1) if isinstance(fits, bool) else None
                score = None if score is None else max(1, min(5, int(round(float(score)))))
            except (KeyError, TypeError, ValueError):
                continue
            if score is not None and 1 <= n <= len(chunk) and verdicts[base[n - 1]] is None:
                verdicts[base[n - 1]] = score
                chunk[n - 1]["reason"] = str(r.get("reason", ""))[:160]
                if score < GOOD:
                    with self._lock:
                        self.reasons.append({"description": chunk[n - 1]["description"], "score": score,
                                             "reason": str(r.get("reason", ""))[:120]})

    def check(self, topic: str, items: list[dict], scope: "_Scoped | None" = None) -> list[int | None]:
        """For each item ({"description", "said", "jpeg", optional "sentence"}): its score 1..5, None not judged. Batches of `batch`.
        A reply with "fits" instead of a score counts as GOOD (true) or 1 (false); numbering from 0 is accepted when it can be told.
        Items a call left without a verdict are asked once more at the end; those still without one are reported as unjudged.
        Each judged item gets its "reason"."""
        verdicts: list[int | None] = [None] * len(items)
        for start in range(0, len(items), self.batch):
            chunk = items[start:start + self.batch]
            self._score(topic, chunk, verdicts, list(range(start, start + len(chunk))), scope)
        missing = [k for k, v in enumerate(verdicts) if v is None]
        for at in range(0, len(missing), self.batch):  # one more try for what is still unjudged
            ids = missing[at:at + self.batch]
            self._score(topic, [items[k] for k in ids], verdicts, ids, scope)
        left = sum(v is None for v in verdicts)
        if left:
            self.count(unjudged=left)
            calllog.degrade("picture_judge", f"{left} of {len(items)} pictures unjudged" + (f" ({self.skipped})" if self.skipped else ""))
        return verdicts

    def choose(self, topic: str, said: str, description: str, jpegs: list[bytes], current_first: bool = False,
               scope: "_Scoped | None" = None) -> int | None:
        """The 0-based index of the candidate that fits best, or None (none fits, or judging is over). One call. With
        current_first, candidate 1 is the picture now on screen, to be kept unless another is clearly better."""
        if not jpegs:
            return None
        current = (" Candidate 1 is the picture chosen now: choose another only when it clearly shows what is said better."
                   if current_first else "")
        data = self._ask(CHOOSE_PROMPT.format(topic=topic, channel=_channel_rules(), said=said, description=description, count=len(jpegs), current=current), jpegs, scope,
                         PictureTask(topic, PICTURE_RULES, said=said, description=description, current_first=current_first))
        best = None if data is None else data.get("best")
        return best - 1 if isinstance(best, int) and not isinstance(best, bool) and 1 <= best <= len(jpegs) else None


class _Scoped:
    """A PictureJudge's view for one caller (the reels): its own call count and limit, everything else shared with the judge."""

    def __init__(self, parent: PictureJudge, name: str, max_calls: int):
        self.parent, self.name, self.max_calls = parent, name, max_calls
        self.calls = 0
        self._capped = False

    @property
    def skipped(self) -> str:
        return self.parent.skipped

    def count(self, **deltas: int) -> None:
        self.parent.count(**deltas)

    def check(self, topic: str, items: list[dict]) -> list[int | None]:
        return self.parent.check(topic, items, scope=self)

    def choose(self, topic: str, said: str, description: str, jpegs: list[bytes], current_first: bool = False) -> int | None:
        return self.parent.choose(topic, said, description, jpegs, current_first, scope=self)
