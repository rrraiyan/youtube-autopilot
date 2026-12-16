"""Reels: 3 to 5 standalone vertical mini-stories written from the checked long script, in one writer call."""
import json
import re

from autopilot.checks import parse_json
from autopilot.llm import LLM
from autopilot.models import Reel, Script

MIN_REELS, MAX_REELS = 3, 5
MIN_REEL_WORDS, MAX_REEL_WORDS = 90, 150  # hook, lines and cliffhanger together: what the writer is told
SLACK = 10  # a model cannot count exactly; a reel within SLACK words of the range is kept, further out it is rejected
MAX_HOOK_WORDS = 12
# a hook passes when it is short and asks (ends with "?" or starts with a question word), or states a number, or has a
# strong curiosity word. how/what/when/which/who/one/only appear in too many flat sentences to count on their own.
QUESTION_STARTS = frozenset("how what why when where who which did does is are can could would was were".split())
LOOP_WORDS = frozenset("but until nobody never unless except secret why where".split())
LOOP_PHRASES = ("the reason", "no one", "the real", "the truth")
NUMBER_WORDS = frozenset(
    "two three four five six seven eight nine ten hundred thousand million billion trillion first last".split()
)

REEL_PROMPT = """You write vertical reels (YouTube Shorts) for a YouTube channel. Follow the channel playbook for tone.

PLAYBOOK:
{playbook}

The long video below has already been written and fact-checked. Turn it into {count} reels. Each reel is a
standalone mini-story that a stranger can enjoy without having seen the video.

TOPIC: {topic}

THE CHECKED SCRIPT (the only place your facts may come from):
{script}

CHECKED CLAIMS:
{claims}

GRAPHICS (data scenes already checked against the sources; numbered):
{beats}

Rules:
- Use only facts, names, numbers and dates that appear in the checked script above. Add no new fact and no new number.
- Each reel covers one part of the story, in the video's order: reel 1 is part 1, and so on. Every reel is complete in itself.
- Shape of a reel: the "hook" is spoken first and must grab in the first 2 seconds; it raises one open question the
  reel answers; the "lines" tell the story and give the payoff; the "cliffhanger" is the last spoken line.
- "hook": 12 words or fewer, in one of these forms: a question; a surprising number or claim; or an open loop using
  words such as "but", "until", "nobody", "the reason". Never open with "In this video" or a greeting.
- "hook_variants": 2 other hooks for the same reel, each built on a different pattern from the others and from "hook".
- "lines": short spoken sentences (under 15 words each) that come after the hook and before the cliffhanger. The hook,
  the lines and the cliffhanger together are {min_words} to {max_words} words. Count them before answering; reels outside that range are rejected.
- "cliffhanger": one line that leaves the question for the next part ("Part 2 shows what they found.") or, in the last
  reel, points to the full video ("The full story is on the channel.").
- "title": 3 to 7 words naming the reel.
- "beats": the numbers (from the GRAPHICS list above, if it has any) of 0 to 2 graphics that fit what this reel says; use no other numbers. [] when none fits.
- "shots" has exactly one picture description per spoken sentence, in order (the hook first, the cliffhanger last): 2 to 5 plain words
  naming what could be shown while that sentence is spoken. When the sentence is about a specific named place,
  object, event or person, start with its proper name, capitalised (e.g. "Gatun Lake from above", "Omar Torrijos"):
  a real photo is searched for it. Add the city or country, capitalised, whenever the name alone could also mean something elsewhere (e.g. "Pantheon Rome dome", "Alexandria Egypt harbour"), so a photo of a same-named place elsewhere is not used.
  When the sentence names nothing specific, use plain lower-case words for a stock video (e.g. "ship rising in canal lock").
{failed}
Answer with JSON only, in this shape:
{shape}
"""

SHAPE = {
    "reels": [
        {
            "title": "...",
            "hook": "...",
            "hook_variants": ["...", "..."],
            "lines": ["..."],
            "shots": ["..."],
            "cliffhanger": "...",
            "beats": [1],
        }
    ]
}


def hook_ok(hook: str) -> bool:
    """Free hook check: 12 words or fewer, and it asks a question, states a number, or has a curiosity word."""
    words = re.findall(r"[\w'’-]+", hook.lower())
    if not words or len(hook.split()) > MAX_HOOK_WORDS:
        return False
    text = " ".join(words)
    return (
        hook.strip().endswith("?")
        or words[0] in QUESTION_STARTS
        or any(c.isdigit() for c in hook)
        or bool(NUMBER_WORDS & set(words))
        or bool(LOOP_WORDS & set(words))
        or any(p in text for p in LOOP_PHRASES)
    )


_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_UNITS.update({w: 20 + 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())})
_UNITS.update({w: i for i, w in enumerate(  # ordinals count as the number: "nineteenth" is 19, "twenty-first" is 21
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth "
    "sixteenth seventeenth eighteenth nineteenth twentieth".split(), 1) if w != "second"})  # "second" is also a unit of time
_SCALES = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
_TOKEN = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?(?:st|nd|rd|th)?|[a-z]+")
_NUM = r"(?:\d+|" + "|".join(sorted([*_UNITS, *_SCALES], key=len, reverse=True)) + r")\b"
_PART = re.compile(rf"\bparts?\s+{_NUM}(?:\s*(?:,|&|,?\s*and)\s*{_NUM})*")  # "Part 2", "Parts 2 and 3", "parts 2, 3"
_BARE = {"one", "first"}  # alone these are mostly idiom ("no one", "at first"), not a fact


def _numbers(text: str) -> set[str]:
    """The numbers in a text as digit strings: "5,000", "five thousand", "19th" and "nineteenth" all compare equal.
    "Part 2" is a pointer to the next reel, not a fact."""
    toks = _TOKEN.findall(_PART.sub(" ", text.lower()))
    found: set[str] = set()
    total = cur = count = 0
    active = from_digit = False
    first = ""

    def flush():
        nonlocal total, cur, count, active, from_digit
        if active and not (count == 1 and first in _BARE):
            found.add(str(total + cur))
        total = cur = count = 0
        active = from_digit = False

    for i, t in enumerate(toks):
        if t[0].isdigit():
            flush()
            v = re.sub(r"(?:st|nd|rd|th)$|,", "", t)
            if "." in v:
                found.add(v)
            else:
                cur, count, active, from_digit, first = int(v), 1, True, True, t
        elif t in _SCALES:
            if not active:
                active, first = True, t
            count += 1
            if t == "hundred":
                cur = max(cur, 1) * 100
            else:
                total, cur = total + max(cur, 1) * _SCALES[t], 0
        elif t in _UNITS:
            v = _UNITS[t]
            if active and (from_digit or not (cur % 100 == 0 or (cur % 100 >= 20 and cur % 10 == 0 and v < 10))):
                flush()
            if not active:
                active, first = True, t
            cur, count = cur + v, count + 1
        elif t == "and" and active and not from_digit and i + 1 < len(toks) and (toks[i + 1] in _UNITS or toks[i + 1] in _SCALES):
            continue  # "one hundred and five"
        else:
            flush()
    flush()
    return found


def reel_problems(script: Script, reels: list[Reel], low: int = MIN_REELS, high: int = MAX_REELS) -> list[str]:
    """The free checks on reel text: how many, how long, readable parts, and no number the long script does not have."""
    problems = []
    if not low <= len(reels) <= high:
        problems.append(f"there were {len(reels)} reels; write {_count_text(low, high)}")
    known = _numbers(script.narration() + " " + " ".join(c.text + " " + c.quote for s in script.sections for c in s.claims))
    for n, r in enumerate(reels, 1):
        words = len(r.spoken().split())
        if not MIN_REEL_WORDS - SLACK <= words <= MAX_REEL_WORDS + SLACK:
            problems.append(f"reel {n} has {words} words; hook, lines and cliffhanger together must be {MIN_REEL_WORDS} to {MAX_REEL_WORDS}")
        if not (r.hook.strip() and r.lines and all(x.strip() for x in r.lines) and r.cliffhanger.strip() and r.shots):
            problems.append(f"reel {n} lacks a hook, lines, shots or a cliffhanger")
        invented = _numbers(r.spoken()) - known
        if invented:
            problems.append(f"reel {n} uses numbers the script does not have: {', '.join(sorted(invented))}")
    return problems


def _count_text(low: int, high: int) -> str:
    return f"exactly {low}" if low == high else f"{low} to {high}"


def _graphics(script: Script) -> list[dict]:
    """The script's kept beats in order: the list the reel prompt numbers."""
    return [b for s in script.sections for b in s.beats]


def _graphic_line(n: int, beat: dict) -> str:
    return f"{n}. {beat.get('type')}: {beat.get('title', '')}"


def _parse(answer: str, graphics: list[dict] = ()) -> list[Reel]:
    data = parse_json(answer)
    items = data.get("reels") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise ValueError('the answer must be {"reels": [...]}')
    picked = [x.get("beats") if isinstance(x, dict) else None for x in items]
    reels = [Reel.from_dict({k: v for k, v in x.items() if k != "beats"} if isinstance(x, dict) else x) for x in items]
    for n, (r, want) in enumerate(zip(reels, picked), 1):
        r.part, r.of = n, len(reels)
        numbers = [w for w in want if isinstance(w, int) and not isinstance(w, bool) and 1 <= w <= len(graphics)] if isinstance(want, list) else []
        r.beats = [dict(graphics[w - 1]) for w in dict.fromkeys(numbers)][:2]  # invalid or repeated numbers are ignored
    return reels


def _prompt(script: Script, playbook: str, low: int = MIN_REELS, high: int = MAX_REELS, failed: str = "") -> str:
    sections = "\n\n".join(f"[{s.heading or n}] {s.narration}" for n, s in enumerate(script.sections, 1))
    claims = "\n".join(f"- {c.text}" for s in script.sections for c in s.claims)
    beats = "\n".join(_graphic_line(n, b) for n, b in enumerate(_graphics(script), 1)) or "(none: use \"beats\": [])"
    return REEL_PROMPT.format(
        playbook=playbook, topic=script.topic, script=f"TITLE: {script.title}\n\n{sections}", claims=claims, beats=beats,
        count=_count_text(low, high), min_words=MIN_REEL_WORDS, max_words=MAX_REEL_WORDS,
        failed=failed, shape=json.dumps(SHAPE, indent=2),
    )


def write_reels(script: Script, playbook: str, llm: LLM, count: int | None = None) -> list[Reel]:
    """One writer call (a second only if the answer was invalid, a third only if a hook failed the hook check).

    Raises ValueError when two answers in a row were invalid: the caller falls back to Shorts cut from the long video.
    A reel whose hook still fails the free hook check after its one regeneration is kept; render_package notes it.
    """
    low, high = (count, count) if count else (MIN_REELS, MAX_REELS)  # the profile may fix the number of reels
    prompt = _prompt(script, playbook, low, high)
    graphics = _graphics(script)
    reels, problem = None, ""
    for _ in range(2):
        retry = f"\nYour previous answer was rejected because {problem}.\nWrite the full answer again.\n" if problem else ""
        try:
            reels = _parse(llm.complete(prompt + retry), graphics)
            found = reel_problems(script, reels, low, high)
            if found:
                raise ValueError("; ".join(found[:3]))
            break
        except ValueError as e:  # json.JSONDecodeError is a ValueError
            reels, problem = None, f"it was invalid: {e}"
    if reels is None:
        raise ValueError(f"no valid reels after two tries ({problem})")
    bad = [n for n, r in enumerate(reels) if not hook_ok(r.hook)]
    if bad:
        named = "; ".join(f'reel {n + 1}: "{reels[n].hook}"' for n in bad)
        again = f"\nThese hooks were rejected (12 words or fewer; a question, a surprising number, or an open loop such as \"but\", \"until\", \"nobody\"): {named}.\nWrite the full answer again with better hooks.\n"
        try:
            better = _parse(llm.complete(prompt + again), graphics)
            # whole list or nothing: the cliffhangers ("Part 2 shows...") belong to the answer they were written in
            if not reel_problems(script, better, low, high) and sum(not hook_ok(b.hook) for b in better) < len(bad):
                reels = better
        except ValueError:
            pass  # the first answer stands, hooks and all
    return reels


def hook_note(reel: Reel) -> str:
    return "ok" if hook_ok(reel.hook) else "failed the hook check (kept)"

