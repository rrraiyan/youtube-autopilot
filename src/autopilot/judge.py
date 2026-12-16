"""Two small helpers that make picture choice understand the topic. Both use only the cheap model and never fail a run.

The picture director rewrites every shot's description once, before pictures are searched, and lists what each description's
words could wrongly bring up ("avoid"). The picture judge looks at the pictures that were chosen, in batches, and sends back
the ones that do not fit the sentence or the topic.
"""
import json
import threading
import time
from typing import Callable

BATCH = 8  # pictures judged per call
MAX_CALLS = 160  # judge calls per video, reels included (about 35 checks, the rest for re-picks)
MAX_FAILURES = 3  # failed calls in a row (network, unreadable reply) before the judge stops asking; a used-up daily quota stops it at once
PER_MINUTE_WAIT = 60.0  # seconds the judge waits after a per-minute 429
MAX_WAITS = 5  # rate-limit waits per video before the judge stops (each costs about 80 s with the client's own retries)
GOOD, WEAK = 4, 3  # scores: GOOD and up is kept; WEAK is kept only when no candidate does better; below WEAK is replaced
MAX_AVOID = 4
MAX_WORDS = 10  # a rewritten description longer than this is not a description

DIRECTOR_PROMPT = """You are the picture director of a YouTube video about: {topic}

Below are the parts of the video. Each has its spoken phrases in order (each phrase is on screen for 2 to 4 seconds, while it is
said) and a draft picture description for every phrase (the draft of the sentence it is in). Rewrite each draft into a description
of what to show WHILE THAT PHRASE IS SAID, to search stock footage and photo sites with, and list what its words could wrongly
bring up. The picture must show the thing the phrase itself names or does (not the sentence's earlier subject); phrases next to
each other about the same thing get different views of it (wide, close-up, people at work, the place). Prefer scenes that can be
filmed (moving water, people working, a camera moving over ruins) over still objects.

Rules for "search":
- 3 to 7 words naming something a camera could photograph, with the topic's context words so it cannot be confused with another
  meaning (e.g. "white quicklime powder in a Roman building", never just "lime"; "Roman concrete harbour wall", never "concrete").
- Never an icon, graphic, diagram, chart, split screen, animation, logo, abstract idea or "researcher at <institution>": say what
  a camera would see instead (e.g. "scientist examining a concrete sample in a laboratory").
- Search words stock sites know: plain nouns and actions, no rare terms on their own ("lime clasts" -> "white lumps in old
  mortar close-up").
- Case: when the picture is of a specific named place, object or person, start with its proper name, capitalised
  ("Pantheon Rome dome"). Otherwise write it all in lower case, even words like roman or egyptian.
- Keep what the draft is about, and keep it a picture that fits its sentence.
Rules for "avoid": 0 to 4 short phrases for things the description's words could wrongly bring up
(e.g. ["citrus fruit", "lemon", "lime fruit"] for quicklime); [] when nothing is likely.
Give exactly one entry per draft, in order.

PARTS (JSON):
{parts}

Answer with JSON only, in this shape:
{{"parts": [{{"part": 0, "shots": [{{"search": "...", "avoid": ["..."]}}]}}]}}
"""

CHECK_PROMPT = """You check the pictures chosen for a YouTube video about: {topic}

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


def direct_pictures(topic: str, groups: list[tuple[list[str], list[str]]], llm) -> tuple[list[list[str]], dict[str, list[str]]]:
    """Better descriptions for the shots of `groups` (each (spoken sentences, draft descriptions)): one model call.

    Returns (descriptions for every group, avoid terms by description). A group whose reply is wrong, or every group when the call
    fails or the reply is not JSON, keeps its drafts (with no avoid terms); a note is printed. Never raises.
    """
    drafts = [list(d) for _, d in groups]
    if not groups:
        return drafts, {}
    parts = [{"part": n, "sentences": s, "drafts": d} for n, (s, d) in enumerate(groups)]
    try:
        reply = llm.complete(DIRECTOR_PROMPT.format(topic=topic, parts=json.dumps(parts, ensure_ascii=False)))
        entries = _parts(reply, len(groups))
    except Exception as e:
        print(f"Picture director skipped: {type(e).__name__}: {e}"[:300])
        return drafts, {}
    out, avoid, bad = [], {}, 0
    for entry, draft in zip(entries, drafts):
        try:
            found, more = _group_shots(entry, draft)
        except (ValueError, KeyError, TypeError, AttributeError):
            out.append(draft)
            bad += 1
            continue
        out.append(found)
        for k, v in more.items():
            avoid.setdefault(k, [])
            avoid[k] += [t for t in v if t not in avoid[k]]
    if bad:
        print(f"Picture director: {bad} of {len(groups)} parts had a bad reply and keep their first descriptions")
    return out, avoid


class PictureJudge:
    """Asks the cheap model (with pictures) whether chosen pictures fit, and which of a few candidates fits best.

    Counts its calls (at most `max_calls`), shared by the long video and the reels. After the first failed call (quota, network,
    unreadable reply) it asks nothing more and `skipped` says why; the caller then keeps what it has. Nothing here raises.
    """

    def __init__(self, llm, max_calls: int = MAX_CALLS, batch: int = BATCH, say: Callable[[str], None] = print,
                 wait: Callable[[float], None] = time.sleep):
        self.llm, self.max_calls, self.batch, self._say, self._wait = llm, max_calls, batch, say, wait
        self.calls = 0
        self.skipped = ""  # why judging stopped; "" while it works
        self.failures = 0  # failed calls in a row
        self.waits = 0  # rate-limit waits so far
        self.stats = {"checked": 0, "rejected": 0, "weak": 0, "replaced": 0}
        self.reasons: list[dict] = []  # why pictures were rejected, for metadata.json
        self._lock = threading.Lock()

    def count(self, **deltas: int) -> None:
        with self._lock:
            for k, v in deltas.items():
                self.stats[k] += v

    def summary(self) -> dict:
        with self._lock:
            return {**self.stats, "calls": self.calls, "skipped": self.skipped, "rejected_because": self.reasons[:40]}

    def line(self) -> str:
        s = self.summary()
        return (f"Picture judge: {s['checked']} checked, {s['rejected']} rejected, {s['weak']} weak, {s['replaced']} replaced "
                f"({s['calls']} calls{', stopped: ' + s['skipped'] if s['skipped'] else ''})")

    def _ask(self, prompt: str, jpegs: list[bytes]) -> dict | None:
        """The model's JSON answer; None when judging is over (failed earlier or the call limit is reached) or this call failed."""
        with self._lock:
            if self.skipped or self.calls >= self.max_calls:
                return None
            self.calls += 1
        try:
            data = json.loads(self.llm.complete_images(prompt, jpegs))
            if isinstance(data, list):  # a bare list of results is the same answer
                data = {"results": data}
            if not isinstance(data, dict):
                raise ValueError("the reply is not a JSON object")
            with self._lock:
                self.failures = 0  # only failures in a row stop the judge
            return data
        except Exception as e:
            why = f"{type(e).__name__}: {e}"[:200]
            daily = "daily" in why.lower()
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
            else:
                self._say(f"Picture judge: a call failed ({why}); going on")
                if limited:
                    self._wait(PER_MINUTE_WAIT)  # a per-minute limit: the next minute has room again
            return None

    def check(self, topic: str, items: list[dict]) -> list[int | None]:
        """For each item ({"description", "said", "jpeg", optional "sentence"}): its score 1..5, None not judged. Batches of `batch`.
        A reply with "fits" instead of a score counts as GOOD (true) or 1 (false). Each judged item gets its "reason"."""
        verdicts: list[int | None] = [None] * len(items)
        for start in range(0, len(items), self.batch):
            chunk = items[start:start + self.batch]
            rows = "\n".join(
                f'Picture {n}: being said: "{i["said"]}"'
                + (f' (in the sentence "{i["sentence"]}")' if i.get("sentence") and i["sentence"] != i["said"] else "")
                + f'; searched for: "{i["description"]}"' for n, i in enumerate(chunk, 1)
            )
            data = self._ask(CHECK_PROMPT.format(topic=topic, rows=rows), [i["jpeg"] for i in chunk])
            if data is None:
                continue  # over, or failed: this batch stays unjudged (a failure also ends the rest)
            results = [r for r in data.get("results") or [] if isinstance(r, dict)]
            if any(str(r.get("picture")) == "0" for r in results):
                continue  # numbered from 0: every verdict would land on the wrong picture, so this batch stays unjudged
            for r in results:
                try:
                    n = int(r["picture"])
                    score = r.get("score")
                    if isinstance(score, bool) or score is None:
                        fits = r.get("fits", score)
                        score = (GOOD if fits else 1) if isinstance(fits, bool) else None
                    score = None if score is None else max(1, min(5, int(round(float(score)))))
                except (KeyError, TypeError, ValueError):
                    continue
                if score is not None and 1 <= n <= len(chunk):
                    verdicts[start + n - 1] = score
                    chunk[n - 1]["reason"] = str(r.get("reason", ""))[:160]
                    if score < GOOD:
                        with self._lock:
                            self.reasons.append({"description": chunk[n - 1]["description"], "score": score,
                                                 "reason": str(r.get("reason", ""))[:120]})
        return verdicts

    def choose(self, topic: str, said: str, description: str, jpegs: list[bytes], current_first: bool = False) -> int | None:
        """The 0-based index of the candidate that fits best, or None (none fits, or judging is over). One call. With
        current_first, candidate 1 is the picture now on screen, to be kept unless another is clearly better."""
        if not jpegs:
            return None
        current = (" Candidate 1 is the picture chosen now: choose another only when it clearly shows what is said better."
                   if current_first else "")
        data = self._ask(CHOOSE_PROMPT.format(topic=topic, said=said, description=description, count=len(jpegs), current=current), jpegs)
        best = None if data is None else data.get("best")
        return best - 1 if isinstance(best, int) and not isinstance(best, bool) and 1 <= best <= len(jpegs) else None
