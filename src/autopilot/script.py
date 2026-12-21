import json
import re

from autopilot import calllog
from autopilot.checks import MIN_WORDS, _normalise, check_claims, check_limits
from autopilot.llm import LLM
from autopilot.models import BEAT_TYPES, Concept, Script, Source
from autopilot.reels import _numbers
from autopilot.research import passages

PROMPT = """You write scripts for a YouTube channel. Follow the channel playbook.

PLAYBOOK:
{playbook}

TOPIC: {topic}

SOURCES (use only these; a line [...] marks text left out, so a quote must never cross a [...] line):
{sources}
{questions}{concept}
Rules:
- Take the channel's angle from the playbook; do not just summarise the sources.
- Tell the story in the order of the playbook's "Story shape" section, and keep every rule below.
- 8 or 9 sections, each 120 to 170 words of narration, 950 to 1,500 words in total. Count the words of each section before answering; short sections are rejected.
- Each claim's "quote" must be copied word for word from the text of the source at its "source_url". One continuous run of the source's words: never shorten it with "..." or join two places.
- Use only the sources given. Every claim's "source_url" must be one of the URLs above.
- Every section needs at least one claim.
- "visual_query" is 2 to 4 plain words for a stock-video search.
- "heading" is 2 to 5 words naming the section's idea; it is shown on screen when the section starts.
- "shots" has exactly one picture description per sentence of that section's narration, in order: 3 to 7 plain words
  naming something a camera could photograph while that sentence is spoken. Add the topic's context words so it cannot be
  confused with another meaning of a word (e.g. "white quicklime powder in a Roman building", never just "lime"; "Roman concrete
  harbour wall", never just "concrete"). Never an icon, graphic, diagram, chart, split screen, logo, abstract idea or "researcher
  at <institution>" (write what the camera sees instead, e.g. "scientist examining a concrete sample in a laboratory"). When the sentence is about a specific named place,
  object, event or person, start with its proper name, capitalised (e.g. "Gatun Lake from above", "Miraflores Locks",
  "Omar Torrijos"): a real photo is searched for it. Add the city or country, capitalised, whenever the name alone could also mean something elsewhere (e.g. "Pantheon Rome dome", "Alexandria Egypt harbour"), so a photo of a same-named place elsewhere is not used.
  When the sentence names nothing specific, use plain lower-case words for a stock video
  (e.g. "ship rising in canal lock").
- "beats" (in each section, may be []) are data scenes shown between the pictures: a graphic, map or diagram drawn
  over a photo. Aim for one about every 30 to 45 seconds of narration and at least 4 in the whole script, and follow
  the planned beats if there are any. Each beat is an object of one of these types, and EVERY value carries a "quote"
  copied word for word from the source text at the beat's "source_url", the same way a claim's quote is. Never write a
  number, year or place the sources do not state. Beat shapes (lat and lon only when the sources name the place):
  {{"type": "compare_bars", "title": "...", "unit": "m", "items": [{{"label": "...", "value": 146.6, "quote": "..."}}]}} (2 to 6 items)
  {{"type": "counter", "title": "...", "value": 2300000, "unit": "blocks", "quote": "..."}}
  {{"type": "timeline", "title": "...", "events": [{{"label": "...", "year": "753 BC", "quote": "..."}}]}} (2 to 6 events)
  {{"type": "process", "title": "...", "steps": [{{"label": "...", "quote": "..."}}]}} (2 to 6 steps)
  {{"type": "map_route", "title": "...", "points": [{{"label": "...", "lat": 31.2, "lon": 29.9, "quote": "..."}}]}} (2 to 6 points)
  All bars of one compare_bars share one unit and compare like with like (never years next to percent); "unit" is a single short word or phrase.
  Every beat also has "source_url" (a URL above) and "source" (that source's short name, shown on screen).
- "shorts" has 2 or 3 objects. Each is a stretch of the narration that makes sense on its own and starts on the most
  surprising moment, running 30 to 60 seconds when spoken. "opening" is the first six or more words, copied exactly,
  of the sentence the Short starts on; "hook" is 2 to 6 words for the Short's opening card.

Answer with JSON only, in this shape:
{shape}
"""

SHAPE = {
    "topic": "...",
    "title": "...",
    "description": "...",
    "tags": ["..."],
    "thumbnail_text": "...",
    "sections": [
        {
            "heading": "...",
            "narration": "...",
            "visual_query": "...",
            "shots": ["..."],
            "claims": [{"text": "...", "source_url": "...", "quote": "..."}],
            "beats": [],
        }
    ],
    "shorts": [{"opening": "...", "hook": "..."}],
}


CONCEPT_PROMPT = """You plan a YouTube video before it is written. Follow the channel playbook.

PLAYBOOK:
{playbook}

TOPIC: {topic}

SOURCES (use only these; a line [...] marks text left out):
{sources}
{questions}
Plan the story. Use only what the sources state.
- "hook": one or two sentences for the first 15 seconds, made the way the playbook's hook rule says (a person in a scene, a
  question made vivid, a surprising number or map fact). When the playbook gives no hook rule, open on a person or a moment in a
  scene, in the middle of it. Never "In this video".
- "question": the one open question that runs through the whole video, in plain words.
- "reveals": exactly three things the viewer learns, in order, one about every 45 to 60 seconds; each one changes how the question looks. The last one answers the question and shows why it matters to the viewer today (in the playbook's terms: its ending).
- "beats": at least 4 planned data scenes, one about every 30 to 45 seconds, each {{"type": one of {types}, "section": 1-based section number, "what": "what it shows, using only numbers, dates and places the sources state", "guess": true or false}}. Make "guess" true for one or two beats that come right before a reveal: the narration pauses and asks the viewer to guess, then the beat gives the answer.
Mix the types; prefer a map_route for a journey, a timeline for dates, compare_bars or a counter for sizes and amounts, a process for how something worked.

Answer with JSON only, in this shape:
{shape}
"""

CONCEPT_SHAPE = {
    "hook": "...",
    "question": "...",
    "reveals": ["...", "...", "..."],
    "beats": [{"type": "timeline", "section": 2, "what": "...", "guess": False}],
}


EDIT_PROMPT = """You are the editor of a YouTube channel. Follow the channel playbook.

PLAYBOOK:
{playbook}

SCRIPT (JSON):
{script}

SOURCE PASSAGES (a claim's "quote" may only come from here; a quote must never cross a [...] line):
{sources}

First grade the script out of 5 on: a hook in the first 15 seconds, a real surprise, clarity, one idea per section,
and a question at the end about this video's own topic (not a generic one). Put the grades and the two weakest
sections' indexes in "review". Then return the full script with those two sections rewritten to be more gripping
(concrete scenes, a turn or surprise, shorter sentences) and the ending question made specific to this topic.
Rules:
- Same JSON shape, the whole script (keep every section's "beats" with their quotes unless you replace a quote with one copied word for word from the passages), and every rule the script was written under: section lengths, one "shots"
  description per sentence (keep any description that starts with "map:" as it is), "heading", "visual_query", and "shorts" objects whose "opening" is copied exactly from a sentence.
- Keep each claim, or replace it with another claim whose "quote" is copied word for word from the passages above. One continuous run of the source's words: never shorten it with "..." or join two places.
{failed}
  Never add a fact the passages do not state.

Answer with JSON only: the script shape below plus a "review" key, e.g.
"review": {{"hook": 4, "surprise": 2, "clarity": 4, "one_idea": 3, "ending": 2, "weakest": [3, 6]}}
{shape}
"""


def _unfence(answer: str) -> str:
    text = answer.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text.removeprefix("```").removeprefix("json")
    if text.endswith("```"):
        text = text[:-3]
    return text


def _parse(answer: str) -> Script:
    return Script.from_dict(json.loads(_unfence(answer)))


def _asked(questions) -> str:
    asked = "\n".join(f"- {q['question']}" for q in questions)
    return f"\nQUESTIONS (make sure the script answers these):\n{asked}\n" if asked else ""


def _concept_problem(d) -> str | None:
    if not isinstance(d, dict):
        return "it was not a JSON object"
    if not all(isinstance(d.get(k), str) and d[k].strip() for k in ("hook", "question")):
        return 'it needs a non-empty "hook" and "question"'
    reveals = d.get("reveals")
    if not isinstance(reveals, list) or len(reveals) != 3 or not all(isinstance(r, str) and r.strip() for r in reveals):
        return '"reveals" must be exactly three non-empty strings'
    beats = d.get("beats")
    if not isinstance(beats, list) or len(beats) < 4 or not all(isinstance(b, dict) and b.get("type") in BEAT_TYPES for b in beats):
        return f'"beats" must be at least 4 objects whose "type" is one of {BEAT_TYPES}'
    return None


def plan_concept(topic: str, sources: list[Source], playbook: str, llm: LLM, questions: list[dict] = ()) -> tuple[Concept, list[dict]]:
    """The step before the script: its hook, the one open question, exactly three reveals, and the planned data beats."""
    prompt = CONCEPT_PROMPT.format(
        playbook=playbook, topic=topic, sources=passages(sources, questions), questions=_asked(questions),
        types=", ".join(BEAT_TYPES), shape=json.dumps(CONCEPT_SHAPE, indent=2),
    )
    problem = None
    for attempt in range(2):  # one retry, as the script writer has
        text = prompt if not problem else f"{prompt}\nYour previous answer was rejected because {problem}.\nAnswer again."
        try:
            d = json.loads(_unfence(llm.complete(text)))
            problem = _concept_problem(d)
        except ValueError as e:
            problem = f"it was invalid: {e}"
        if not problem:
            return Concept(d["hook"].strip(), d["question"].strip(), [r.strip() for r in d["reveals"]]), list(d["beats"])
    raise ValueError(f"the concept step failed: {problem}")


def _concept_text(concept: Concept, plan: list[dict]) -> str:
    lines = [
        "\nCONCEPT (decided before writing; the script must deliver it):",
        f"- Open with this hook: {concept.hook}",
        f"- The one question kept open through the whole video: {concept.question}",
        "- Three reveals, in this order, one about every 45 to 60 seconds, the last one answering the question and saying why it matters today:",
        *[f"  {n}. {r}" for n, r in enumerate(concept.reveals, 1)],
        "- Pay the question off at the end, before the closing question to the viewers.",
    ]
    if plan:
        lines.append("- Planned data beats (fill each with values and source quotes from the sources; where \"guess\" is true the narration "
                     "stops just before it and asks the viewer to guess, and the beat answers):")
        lines += [f"  - section {b.get('section', '?')}: {b.get('type')}: {b.get('what', '')}" + (" (pause and guess)" if b.get("guess") else "")
                  for b in plan]
    return "\n".join(lines) + "\n"


_norm = _normalise  # the same comparison the claim check uses: an en dash or a comma is not a different quote


def _number_ok(v: dict) -> bool:
    """A value's number (or a timeline year) must be in its own quote, digits or spelled out ("two thousand" is 2000)."""
    for key in ("value", "year"):
        x = v.get(key)
        if isinstance(x, float) and x.is_integer():
            x = int(x)
        if isinstance(x, (int, float, str)) and not isinstance(x, bool):
            have = _numbers(str(x))
            if have and not have <= _numbers(v["quote"]):
                return False
    return True


def _values(beat: dict) -> list[dict]:
    """The entries of a beat that each carry a value and need a source quote."""
    for key in ("items", "events", "steps", "points"):
        if isinstance(beat.get(key), list):
            return beat[key]
    return [beat]  # a counter holds its one value itself


QUOTE_MATCH = 0.85  # share of a quote's words one source sentence must hold when the writer did not copy it exactly
MIN_ENTRIES = {"compare_bars": 2, "timeline": 2, "process": 2, "map_route": 2}  # fewer and the graphic says nothing


def _sentences(text: str) -> list[tuple[str, str]]:
    """Each sentence of a source, raw (for its numbers) and normalised (for its words)."""
    return [(raw, _norm(raw)) for raw in re.split(r"(?<=[.!?])\s+|\n+", text) if raw.strip()]


def _quote_ok(v: dict, sources: list[list[tuple[str, str]]]) -> bool:
    """A value's quote is in a source word for word, or one source sentence holds QUOTE_MATCH of its words and also
    has the value's number: the writer may change a word of a quote, never the number it shows."""
    quote = v.get("quote")
    if not (isinstance(quote, str) and quote.strip()) or not _number_ok(v):
        return False
    q = _norm(quote)
    words = set(q.split())
    want = _value_numbers(v)
    for sentences in sources:
        for raw, norm in sentences:
            if q in norm:
                return True
            if len(words) >= 4 and len(words & set(norm.split())) >= QUOTE_MATCH * len(words) and want <= _numbers(raw):
                return True
    return False


def _value_numbers(v: dict) -> set[str]:
    have = set()
    for key in ("value", "year"):
        x = v.get(key)
        if isinstance(x, float) and x.is_integer():
            x = int(x)
        if isinstance(x, (int, float, str)) and not isinstance(x, bool):
            have |= _numbers(str(x))
    return have


def clean_beats(script: Script, sources: list[Source]) -> int:
    """Keeps only the values whose quote is found in a source (see _quote_ok) and whose number is in that quote; drops a beat
    left with too few values to draw. Returns how many beats were dropped."""
    split = [_sentences(s.text) for s in sources]
    dropped = 0
    for section in script.sections:
        kept = []
        for beat in section.beats:
            values = _values(beat)
            good = [v for v in values if isinstance(v, dict) and _quote_ok(v, split)]
            bad = [v for v in values if not (isinstance(v, dict) and _quote_ok(v, split))]
            for v in bad:
                print(f"Graphic value without a source: {beat.get('type')} {beat.get('title', '')}: "
                      f"{str(v.get('quote', '') if isinstance(v, dict) else v)[:90]!r}")
            enough = len(good) >= MIN_ENTRIES.get(beat.get("type"), 1)
            if values and enough:
                if bad:
                    values[:] = good  # keep the graphic with the values that have a source
                kept.append(beat)
            else:
                dropped += 1
                print(f"Graphic dropped: {beat.get('type')} {beat.get('title', '')} ({len(good)} of {len(values)} values have a source)")
        section.beats = kept
    return dropped


EXPANDS = 2  # times a short script goes back to its writer to be lengthened


def write_script(topic: str, sources: list[Source], playbook: str, llm: LLM, questions: list[dict] = (),
                 concept: Concept | None = None, plan: list[dict] = ()) -> Script:
    """`concept` and `plan` come from plan_concept; without them the script is written as before, with no concept."""
    prompt = PROMPT.format(
        playbook=playbook,
        topic=topic,
        sources=passages(sources, questions),
        questions=_asked(questions),
        concept=_concept_text(concept, list(plan)) if concept else "",
        shape=json.dumps(SHAPE, indent=2),
    )
    try:
        script = _parse(llm.complete(prompt))
    except ValueError as e:  # json.JSONDecodeError is a ValueError
        retry = f"{prompt}\nYour previous answer was rejected because it was invalid: {e}.\nWrite the full answer again."
        script = _parse(llm.complete(retry))
    for _ in range(EXPANDS):  # some models write short (16 Dec: Nemotron 3 Ultra, 798 words twice): give the draft back to lengthen
        words = len(script.narration().split())
        if words >= MIN_WORDS:
            break
        expand = (f"{prompt}\nYour previous answer was rejected because it had only {words} words of narration; the narration "
                  f"must be at least {MIN_WORDS} words and every section 120 to 170 words. Here is that answer. Keep its story, "
                  f"claims, quotes and beats, and lengthen every section shorter than 120 words with concrete detail stated in "
                  f"the source passages (one \"shots\" description per new sentence). Answer with the whole script.\n"
                  f"PREVIOUS ANSWER:\n{json.dumps(script.to_dict(), indent=2)}")
        try:
            longer = _parse(llm.complete(expand))
        except ValueError:
            break  # the draft we have stands; the checks report its length
        if len(longer.narration().split()) > words:
            script = longer
    script.topic = topic
    if concept:
        script.concept = concept
    dropped = clean_beats(script, sources)
    print(f"Graphics: {sum(len(x.beats) for x in script.sections)} kept, {dropped} dropped (no word-for-word source quote or number not in its quote)")
    return script


def edit_script(script: Script, passages_text: str, playbook: str, writer: LLM, sources: list[Source]) -> Script:
    """One writer call that improves the story and repairs quotes not found in the sources. Kept only if it adds no new quote or limit problem."""
    failed = check_claims(script, sources)
    prompt = EDIT_PROMPT.format(
        playbook=playbook, script=json.dumps(script.to_dict(), indent=2), sources=passages_text,
        shape=json.dumps(SHAPE, indent=2),
        failed="".join(f"- Replace this quote, it is not word for word in the sources: {i.detail}\n" for i in failed),
    )
    edited = None
    for attempt in (1, 2):  # an unreadable answer is asked for once more before the first draft is kept
        try:
            edited = _parse(writer.complete(prompt))
            break
        except Exception as e:  # unreadable or the writer failed
            print(f"Edit pass: {type(e).__name__}" + ("; asking once more" if attempt == 1 else ""))
            if attempt == 2:
                print(f"Edit pass skipped: {type(e).__name__}")
                calllog.degrade("edit_pass", f"the edit pass failed twice ({type(e).__name__}); the first draft stands")
    if edited is None:
        return script
    edited.topic = script.topic
    edited.concept = script.concept  # the plan is not the editor's to change
    clean_beats(edited, sources)
    for old, new in zip(script.sections, edited.sections):
        if not new.beats:  # an editor that dropped a section's beats keeps the writer's
            new.beats = old.beats
    # an edit may keep a draft's bad quotes (the checks then fail the run as before) but never add new ones
    claims = check_claims(edited, sources)
    known = {i.detail for i in failed}
    new = [i for i in claims if i.detail not in known]
    problems = check_limits(edited) or (new and claims)
    if problems:
        print(f"Edit pass dropped, the first draft stands: {problems[0].detail}")
        return script
    changed = sum(a.narration != b.narration for a, b in zip(script.sections, edited.sections))
    print(f"Edit pass: {changed} of {len(edited.sections)} sections rewritten")
    return edited


REPAIR_PROMPT = """You are the fact editor of a YouTube channel. A reviewer found these problems in the script below:
{problems}
Fix only those: reword each claim or sentence named so it says no more and no less than its source quote (or, for a
theory or guess, say plainly that it is one). Keep every other sentence, claim, quote, beat, shot and the section
lengths as they are. Never add a fact the passages do not state.

SCRIPT (JSON):
{script}

SOURCE PASSAGES:
{sources}

Answer with JSON only, the whole script in this shape:
{shape}
"""


def repair_facts(script: Script, problems: list[str], passages_text: str, writer: LLM, sources: list[Source]) -> Script:
    """One writer call that fixes the claims the fact review named. The original script comes back when the answer is
    unreadable or the repair adds a quote or length problem; the checks then run again on whichever script is returned."""
    prompt = REPAIR_PROMPT.format(problems="".join(f"- {p}\n" for p in problems), script=json.dumps(script.to_dict(), indent=2),
                                  sources=passages_text, shape=json.dumps(SHAPE, indent=2))
    try:
        fixed = _parse(writer.complete(prompt))
    except Exception as e:
        print(f"Fact repair skipped: {type(e).__name__}")
        calllog.degrade("fact_repair", f"the fact repair failed ({type(e).__name__}); the script keeps the problems the review named")
        return script
    fixed.topic, fixed.concept = script.topic, script.concept
    clean_beats(fixed, sources)
    for old, new in zip(script.sections, fixed.sections):
        if not new.beats:
            new.beats = old.beats
    if check_limits(fixed) or check_claims(fixed, sources):
        print("Fact repair dropped: it broke a quote or the length limits")
        return script
    changed = sum(a.narration != b.narration for a, b in zip(script.sections, fixed.sections))
    print(f"Fact repair: {changed} of {len(fixed.sections)} sections changed")
    return fixed
