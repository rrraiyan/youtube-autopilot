import json

from autopilot.checks import MIN_WORDS, check_claims, check_limits
from autopilot.llm import LLM
from autopilot.models import Script, Source
from autopilot.research import passages

PROMPT = """You write scripts for a YouTube channel. Follow the channel playbook.

PLAYBOOK:
{playbook}

TOPIC: {topic}

SOURCES (use only these; a line [...] marks text left out, so a quote must never cross a [...] line):
{sources}
{questions}
Rules:
- Take the channel's angle from the playbook; do not just summarise the sources.
- Tell the story in the order of the playbook's "Story shape" section, and keep every rule below.
- 8 or 9 sections, each 120 to 170 words of narration, 950 to 1,500 words in total. Count the words of each section before answering; short sections are rejected.
- Each claim's "quote" must be copied word for word from the text of the source at its "source_url". One continuous run of the source's words: never shorten it with "..." or join two places.
- Use only the sources given. Every claim's "source_url" must be one of the URLs above.
- Every section needs at least one claim.
- "visual_query" is 2 to 4 plain words for a stock-video search.
- "heading" is 2 to 5 words naming the section's idea; it is shown on screen when the section starts.
- "shots" has exactly one picture description per sentence of that section's narration, in order: 2 to 5 plain words
  naming what could be shown while that sentence is spoken. When the sentence is about a specific named place,
  object, event or person, start with its proper name, capitalised (e.g. "Gatun Lake from above", "Miraflores Locks",
  "Omar Torrijos"): a real photo is searched for it. Add the city or country, capitalised, whenever the name alone could also mean something elsewhere (e.g. "Pantheon Rome dome", "Alexandria Egypt harbour"), so a photo of a same-named place elsewhere is not used.
  When the sentence names nothing specific, use plain lower-case words for a stock video
  (e.g. "ship rising in canal lock").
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
        }
    ],
    "shorts": [{"opening": "...", "hook": "..."}],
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
- Same JSON shape, the whole script, and every rule the script was written under: section lengths, one "shots"
  description per sentence (keep any description that starts with "map:" as it is), "heading", "visual_query", and "shorts" objects whose "opening" is copied exactly from a sentence.
- Keep each claim, or replace it with another claim whose "quote" is copied word for word from the passages above. One continuous run of the source's words: never shorten it with "..." or join two places.
{failed}
  Never add a fact the passages do not state.

Answer with JSON only: the script shape below plus a "review" key, e.g.
"review": {{"hook": 4, "surprise": 2, "clarity": 4, "one_idea": 3, "ending": 2, "weakest": [3, 6]}}
{shape}
"""


def _parse(answer: str) -> Script:
    text = answer.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text.removeprefix("```").removeprefix("json")
    if text.endswith("```"):
        text = text[:-3]
    return Script.from_dict(json.loads(text))


def write_script(topic: str, sources: list[Source], playbook: str, llm: LLM, questions: list[dict] = ()) -> Script:
    asked = "\n".join(f"- {q['question']}" for q in questions)
    prompt = PROMPT.format(
        playbook=playbook,
        topic=topic,
        sources=passages(sources, questions),
        questions=f"\nQUESTIONS (make sure the script answers these):\n{asked}\n" if asked else "",
        shape=json.dumps(SHAPE, indent=2),
    )
    problem = None
    try:
        script = _parse(llm.complete(prompt))
        words = len(script.narration().split())
        if words < MIN_WORDS:  # small models write short; one chance to expand
            problem = f"it had only {words} words of narration; every section must be 120 to 170 words"
    except ValueError as e:  # json.JSONDecodeError is a ValueError
        problem = f"it was invalid: {e}"
    if problem:
        retry = f"{prompt}\nYour previous answer was rejected because {problem}.\nWrite the full answer again."
        script = _parse(llm.complete(retry))
    script.topic = topic
    return script


def edit_script(script: Script, passages_text: str, playbook: str, writer: LLM, sources: list[Source]) -> Script:
    """One writer call that improves the story and repairs quotes not found in the sources. Kept only if it adds no new quote or limit problem."""
    failed = check_claims(script, sources)
    prompt = EDIT_PROMPT.format(
        playbook=playbook, script=json.dumps(script.to_dict(), indent=2), sources=passages_text,
        shape=json.dumps(SHAPE, indent=2),
        failed="".join(f"- Replace this quote, it is not word for word in the sources: {i.detail}\n" for i in failed),
    )
    try:
        edited = _parse(writer.complete(prompt))
    except Exception as e:  # unreadable or the writer failed: the first draft stands
        print(f"Edit pass skipped: {type(e).__name__}")
        return script
    edited.topic = script.topic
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
